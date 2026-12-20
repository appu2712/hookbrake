"""One definition of the character-per-token estimate.

`CHARS_PER_TOKEN` was defined in five modules: `profit.py`, `mcpcost.py`, `harness.py`, `ledger.py` and `ceiling.py`.
All five held 4, so no figure was ever divided by a different number - but three different rounding treatments sat
behind that one number (floor in `ledger`, ceiling in `mcpcost`, float in `profit`, `harness` and `ceiling`), and a
sixth module written later could have picked any of them, or 3.5, without any test noticing.

So: one constant, one place, and the rounding named rather than implied. `test_one_constant` fails if a second
definition appears anywhere in the package.
"""

from __future__ import annotations

#: Characters per token, a rough local estimate. Not a provider tokenizer and not a bill; every field that uses it says
#: "est" or "characters / 4".
CHARS_PER_TOKEN = 4


def tokens_estimate(chars: int) -> float:
    """The plain estimate: characters over the constant, no rounding."""
    return chars / CHARS_PER_TOKEN


def tokens_floor(chars: int) -> int:
    """The conservative integer estimate: never more tokens than the characters justify."""
    return int(chars) // CHARS_PER_TOKEN


def tokens_ceil(chars: int) -> int:
    """The upper integer estimate: never fewer, for a cost ceiling."""
    return (int(chars) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN
