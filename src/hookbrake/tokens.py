"""Local token estimate with an explicit interval, used as a fail-closed gate before HookBrake replaces output.

No provider tokenizer is bundled, so every number here is an estimate and says so. The interval is a HEURISTIC
interval derived from a per-class factor table, not a mathematical bound on the true count, and the docstrings say
"heuristic" wherever a reader might otherwise take it for a guarantee. Same-class comparisons are the only place the
point estimate is trusted, because there the factor cancels. What the interval adds is the
thing the audit asked for (finding A5): a candidate is only accepted when it is smaller under the *uncertain* view
of both texts, not merely under one heuristic point estimate.

Two comparisons are possible:

* Same content class (a test log against the digest of that test log): the per-character factor cancels, so the
  comparison uses the point estimate, which is what the shipped gate has always done.
* Different content classes (a JSON document against a prose summary): the factors do not cancel, so the
  comparison requires the candidate's upper bound to fall below the original's lower bound. If it does not, the
  original is kept.

The per-class factors are documented in `docs/audit/benchmark-register.md`; they bracket observed tokenizer
behaviour per class and are deliberately wide. `calibration_version` changes when the table changes, so a
recorded decision can be reproduced against the table that produced it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

CALIBRATION_VERSION = "hb-1"

_TOKENISH = re.compile(r"\w+|[^\w\s]")

# (expected, lower, upper) tokens per character, by content class.
#
# The classes are deliberately few. A digest, a log line and a JSON body all tokenise at roughly the same
# characters-per-token rate, and splitting them apart made the comparison refuse its own digests. What really
# differs is script (CJK is 4-8x denser than ASCII) and long random tokens (base64, hashes), so only those get
# their own class. Everything ASCII is one class, and a comparison inside one class uses point estimates because
# the factor cancels.
_FACTORS = {
    "ascii-text": (0.25, 0.18, 0.42),
    "cjk": (1.20, 0.60, 2.00),
    "mixed": (0.45, 0.18, 2.00),
}


@dataclass(frozen=True)
class TokenEstimate:
    """A token count with the interval it lives in, and how it was obtained."""

    expected: int
    lower: int
    upper: int
    method: str
    model: str = "unknown"
    calibration_version: str = CALIBRATION_VERSION
    content_class: str = "ascii-text"
    coverage: str = "heuristic"


# CJK scripts and full-width punctuation: the ranges where one character is roughly one token in ASCII-era
# tokenizers. Emoji, symbols and accented Latin are non-ASCII but not CJK, and counting them as CJK mislabelled every
# emoji-heavy payload as the densest class (found while measuring the tokenizer error, 13 Dec 2026).
_CJK_RANGES = (
    (0x1100, 0x11FF), (0x2E80, 0x303F), (0x3040, 0x30FF), (0x3130, 0x318F), (0x31C0, 0x31EF),
    (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xA960, 0xA97F), (0xAC00, 0xD7AF), (0xF900, 0xFAFF),
    (0xFE30, 0xFE4F), (0xFF00, 0xFFEF), (0x20000, 0x2FA1F),
)


def _is_cjk(ch: str) -> bool:
    cp = ord(ch)
    for lo, hi in _CJK_RANGES:
        if lo <= cp <= hi:
            return True
    return False


def content_class(text: str) -> str:
    """Content class used only to decide whether two texts are comparable at all.

    Script and long random tokens change tokens-per-character by several times; formatting does not. A digest of
    a log is therefore the same class as the log, which is what makes the same-class comparison usable.

    "cjk" means CJK script specifically, not "any non-ASCII byte": emoji, maths symbols and accented Latin are
    "mixed", because they tokenise nothing like CJK and treating them as CJK overstated their cost by several times.
    """
    if not text:
        return "ascii-text"
    non_ascii = 0
    cjk = 0
    for ch in text:
        if ord(ch) > 127:
            non_ascii += 1
            if _is_cjk(ch):
                cjk += 1
    if not non_ascii:
        return "ascii-text"
    if cjk and cjk / len(text) >= 0.25:
        return "cjk"
    if non_ascii / len(text) >= 0.05:
        return "mixed"
    return "ascii-text"


def estimate(text: str, model: str = "unknown") -> TokenEstimate:
    """Token estimate for `text`, with a lower and an upper bound for its content class."""
    if not text:
        return TokenEstimate(0, 0, 0, "empty", model, CALIBRATION_VERSION, "ascii-code-or-log", "exact-empty")
    cls = content_class(text)
    k_exp, k_low, k_high = _FACTORS[cls]
    # The class factor has to drive the point estimate, not just the interval. The shipped code computed
    # `max(len/4, token_runs)`, which ignores the class table entirely: a 2,000-character CJK document estimated
    # 500 tokens against a real count of roughly 2,000-3,000 (the review's example), because chars/4 was applied
    # to a script where one character is about one token.
    by_class = math.ceil(len(text) * k_exp)
    by_runs = len(_TOKENISH.findall(text))
    expected = max(by_class, by_runs)
    lower = min(expected, max(1, int(len(text) * k_low)))
    upper = max(expected, math.ceil(len(text) * k_high), by_runs)
    return TokenEstimate(expected, lower, upper, f"heuristic:chars/4+runs:{CALIBRATION_VERSION}",
                         model, CALIBRATION_VERSION, cls, "heuristic")


def exact_estimate(text: str, model: str) -> Optional["TokenEstimate"]:
    """Estimate from a local exact tokenizer when one is installed for `model`, else None.

    `coverage` is "exact-local": exact for the payload this wrapper can see, with a local tokenizer. It is not
    provider session accounting (no envelope, no cache accounting, no reasoning tokens), and nothing downstream may
    present it as such.
    """
    from .tokenizers import count_exact

    n = count_exact(text, model)
    if n is None:
        return None
    cls = content_class(text)
    return TokenEstimate(n, n, n, "exact-local", model, CALIBRATION_VERSION, cls, "exact-local")


def estimate_tokens(text: str) -> int:
    """Point estimate, kept for callers that only need one number."""
    return estimate(text).expected


def is_smaller(original: str, candidate: str) -> bool:
    """True when `candidate` is estimated to use fewer tokens than `original`.

    Same content class: point estimates decide (the class factor cancels). Different classes: the candidate's
    upper bound must fall below the original's lower bound, because the factors no longer cancel.
    """
    o, c = estimate(original), estimate(candidate)
    if o.content_class == c.content_class:
        return c.expected < o.expected
    return c.upper < o.lower


def savings_lower(original: str, candidate: str) -> int:
    """Conservative lower bound on the tokens saved: original's lower bound minus candidate's upper bound."""
    o, c = estimate(original), estimate(candidate)
    return o.lower - c.upper
