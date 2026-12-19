"""Parser protocol and shared helpers.

A parser recognises one tool's complete diagnostic structure and returns events. It must be able to say "not mine"
without consuming anything, and it must never throw: a parser failure degrades to the generic fallback or to no
candidate at all, never to a crash in the wrapper.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Sequence, Tuple

from .events import DiagnosticEvent

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_CMP = re.compile(r"assert\s+(.+?)\s*(==|!=|<=|>=|<|>)\s*(.+?)\s*$")


def clean(text: str) -> List[str]:
    """Lines with terminal escapes removed, which is the only normalisation every parser shares."""
    return [ANSI.sub("", line) for line in text.splitlines()]


def comparison(message: str) -> Tuple[str, str, str]:
    """(left, operator, right) for an assertion comparison, or empty strings."""
    m = _CMP.search(message)
    if not m:
        return "", "", ""
    return m.group(1).strip(), m.group(2), m.group(3).strip()


@dataclass
class Parser:
    """A tool parser. `detect` decides ownership cheaply; `parse` builds the events."""

    name: str
    phase: str
    priority: int = 100

    def detect(self, lines: Sequence[str]) -> bool:  # pragma: no cover - overridden
        raise NotImplementedError

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:  # pragma: no cover - overridden
        raise NotImplementedError

    def safe_parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        """Parse without ever raising: a parser bug must not cost the original output."""
        try:
            return self.parse(lines)
        except Exception:  # noqa: BLE001
            return []
