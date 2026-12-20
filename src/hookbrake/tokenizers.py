"""Optional exact tokenizers, loaded locally, never silently downloaded or called out to.

The fourth directive (section 3) scopes the standard-library-only rule to the core installation and authorises
optional tokenizer dependencies. This module is that seam:

* **identification** maps a model name to a tokenizer family and says whether the mapping is one whose contract is
  known;
* **optional loading** imports a local package only when it is already installed, and never fetches assets or
  contacts a service;
* **explicit unsupported handling** returns a reason rather than a guess;
* **dependency-free fallback** is the heuristic in `tokens.py`, which stays the default and the only path when no
  package is present;
* **calibration** measures the heuristic's error against an exact count on fixtures, so the estimate's uncertainty is
  measured rather than asserted.

What this does **not** do: it does not reproduce provider session accounting. It counts the payload the wrapper can
see, with a local tokenizer. A provider's message envelope, caching behaviour and internal reasoning tokens are
outside anything measured here, and no number from this module may be described as a provider token count.
"""

from __future__ import annotations

import importlib
import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

# Model name prefix -> (tokenizer family, whether the family's contract is known well enough to call the count exact
# for a payload). Only families whose tokenizer is available as a local package can ever be counted exactly; the
# mapping is still recorded for the others so an unsupported model reports *why*.
_FAMILIES: Tuple[Tuple[str, str, bool], ...] = (
    ("gpt-4o", "o200k_base", True),
    ("gpt-4.1", "o200k_base", True),
    ("gpt-4", "cl100k_base", True),
    ("gpt-3.5", "cl100k_base", True),
    ("o1", "o200k_base", True),
    ("o3", "o200k_base", True),
    ("o4", "o200k_base", True),
    ("text-embedding", "cl100k_base", True),
    ("codex", "o200k_base", True),
    ("claude", "claude-local", False),
    ("gemini", "gemini-local", False),
)

# Local package that can provide each family, and whether loading it needs anything beyond `import`.
_PACKAGES: Dict[str, Tuple[str, ...]] = {
    "o200k_base": ("tiktoken",),
    "cl100k_base": ("tiktoken",),
    "claude-local": (),
    "gemini-local": (),
}

_ENCODING_NAMES = {"o200k_base": "o200k_base", "cl100k_base": "cl100k_base"}

# Fixtures used to measure the heuristic's error. They are the five classes the directive names.
FIXTURES: Dict[str, str] = {
    "unicode": "café naïve résumé — déjà vu, Größe, coöperate, Ærøskøbing\n",
    "cjk": "日本語のテキストです。中文测试文本。한국어 텍스트입니다.\n" * 4,
    "emoji": "ship it 🚀🔥✅👩‍💻🧪\n" * 6,
    "source_code": "def compact(text: str) -> Optional[str]:\n    return text.strip() if text else None\n",
    "structured": '{"rows": [{"id": 1, "price": 1.5000}, {"id": 2, "price": 0.5000}]}\n',
}


@dataclass(frozen=True)
class Provider:
    """What was found for a model, and whether a count from it is exact for a payload."""

    model: str
    family: str
    available: bool
    exact: bool
    reason: str = ""
    counter: Optional[Callable[[str], int]] = None


@dataclass
class Calibration:
    """Measured heuristic error against an exact count, per fixture."""

    fixture: str
    exact: Optional[int]
    heuristic: int
    error_ratio: Optional[float]
    note: str = ""


def family_for(model: str) -> Tuple[str, bool]:
    """Tokenizer family and contract-known flag for a model name; ("unknown", False) when unmapped."""
    name = (model or "").strip().lower()
    for prefix, family, known in _FAMILIES:
        if name.startswith(prefix):
            return family, known
    return "unknown", False


def _load_counter(family: str) -> Tuple[Optional[Callable[[str], int]], str]:
    """Load a local counter for `family`, or explain why there is none. Never downloads or calls out."""
    packages = _PACKAGES.get(family, ())
    if not packages:
        return None, f"no local tokenizer package exists for {family}"
    for package in packages:
        try:
            mod = importlib.import_module(package)
        except ImportError:
            continue
        except Exception as exc:  # noqa: BLE001 - a broken optional dependency must not break the wrapper
            return None, f"{package} failed to import: {exc.__class__.__name__}"
        name = _ENCODING_NAMES.get(family)
        if name is None:
            return None, f"no encoding name for {family}"
        try:
            enc = mod.get_encoding(name)
        except Exception as exc:  # noqa: BLE001
            return None, f"{package} has no encoding {name}: {exc.__class__.__name__}"
        return (lambda text, _enc=enc: len(_enc.encode(text, disallowed_special=()))), f"{package}:{name}"
    return None, f"{'/'.join(packages)} is not installed"


def provider_for(model: str) -> Provider:
    """Resolve a model to a provider. Unsupported models say so; they never fall back to a different family."""
    family, known = family_for(model)
    if family == "unknown":
        return Provider(model or "", family, False, False, "unsupported model: no tokenizer mapping")
    counter, why = _load_counter(family)
    if counter is None:
        return Provider(model, family, False, False, why)
    if not known:
        return Provider(model, family, True, False, f"{family} counter loaded but its payload contract is unverified")
    return Provider(model, family, True, True, why, counter)


def count_exact(text: str, model: str) -> Optional[int]:
    """Exact local payload token count, or None when no exact counter exists for this model."""
    if not text:
        return 0
    p = provider_for(model)
    if not (p.available and p.exact and p.counter is not None):
        return None
    try:
        return int(p.counter(text))
    except Exception:  # noqa: BLE001 - a tokenizer failure must degrade to the heuristic, not raise
        return None


def calibrate(model: str, fixtures: Optional[Dict[str, str]] = None) -> List[Calibration]:
    """Measure the heuristic's error against the exact count on each fixture.

    With no exact counter available the result says so per fixture rather than reporting a zero error, which would
    read as "the heuristic is exact".
    """
    from .tokens import estimate

    out: List[Calibration] = []
    for name, text in (fixtures or FIXTURES).items():
        heuristic = estimate(text).expected
        exact = count_exact(text, model)
        if exact is None:
            out.append(Calibration(name, None, heuristic, None, "no exact counter available"))
            continue
        ratio = (heuristic - exact) / exact if exact else 0.0
        out.append(Calibration(name, exact, heuristic, ratio, ""))
    return out


def calibration_summary(model: str) -> str:
    """One line per fixture: what the heuristic said, what the exact count was, and the ratio between them."""
    rows = calibrate(model)
    lines = []
    for row in rows:
        if row.exact is None:
            lines.append(f"{row.fixture}: heuristic {row.heuristic}, exact unavailable ({row.note})")
        else:
            lines.append(f"{row.fixture}: heuristic {row.heuristic}, exact {row.exact}, error {row.error_ratio:+.1%}")
    return "\n".join(lines)
