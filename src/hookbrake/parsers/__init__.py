"""Tool parsers, one module per tool, behind one registry.

`parse` walks the registry in priority order and takes the first parser that recognises the text and produces events.
It reports which parser claimed the text and at what confidence, so a caller can tell a structured match from the
generic fallback, and it returns None when nothing recognised the text at all: that None is the contract for "keep the
native output".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from .base import Parser, clean
from .events import DiagnosticEvent, Excerpt, Frame, Location

__all__ = ["DiagnosticEvent", "Excerpt", "Frame", "Location", "ParseResult", "PARSERS", "parse"]

from .gcc import ClangParser, GccParser  # noqa: E402
from .hbdiag import HbDiagParser  # noqa: E402
from .generic import GenericParser  # noqa: E402
from .git import GitParser  # noqa: E402
from .go import GoParser  # noqa: E402
from .jest_parser import JestParser  # noqa: E402
from .pytest_parser import PytestParser  # noqa: E402
from .python_traceback import PythonTracebackParser  # noqa: E402
from .rustc import RustcParser  # noqa: E402
from .typescript import TypeScriptParser  # noqa: E402

PARSERS: Sequence[Parser] = (
    HbDiagParser(),
    PytestParser(),
    JestParser(),
    PythonTracebackParser(),
    GoParser(),
    RustcParser(),
    TypeScriptParser(),
    GitParser(),
    ClangParser(),
    GccParser(),
    GenericParser(),
)


@dataclass
class ParseResult:
    events: List[DiagnosticEvent]
    parser: str
    confidence: float

    @property
    def complete(self) -> bool:
        """A structured parser matched, rather than the generic fallback."""
        return self.parser != "generic" and self.confidence >= 0.8


def parse(text: str, minimum: int = 40) -> Optional[ParseResult]:
    """The first parser that recognises `text` and produces events, or None."""
    if not text or len(text) < minimum:
        return None
    lines = clean(text)
    for parser in PARSERS:
        try:
            if not parser.detect(lines):
                continue
        except Exception:  # noqa: BLE001
            continue
        events = parser.safe_parse(lines)
        if events:
            confidence = min(e.confidence for e in events)
            return ParseResult(events, parser.name, confidence)
    return None
