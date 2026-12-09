"""Local token estimate, used as a fail-closed gate before HookBrake replaces any output.

This is a heuristic, not a provider tokenizer. It is labelled "inferred" everywhere it is reported and is
never presented as a bill. Its one job is to answer "is this replacement smaller than the original?" for
two texts seen in the same session, where a consistent estimate is enough.
"""

from __future__ import annotations

import math
import re

_TOKENISH = re.compile(r"\w+|[^\w\s]")


def estimate_tokens(text: str) -> int:
    """Rough token count: the larger of characters / 4 and the number of word and punctuation runs."""
    if not text:
        return 0
    by_chars = math.ceil(len(text) / 4)
    by_runs = len(_TOKENISH.findall(text))
    return max(by_chars, by_runs)


def is_smaller(original: str, candidate: str) -> bool:
    """True when the candidate is estimated to use fewer tokens than the original."""
    return estimate_tokens(candidate) < estimate_tokens(original)
