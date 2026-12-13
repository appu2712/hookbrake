"""Jest and Vitest: the failing test, the values it disagreed about, and where."""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import FAIL, DiagnosticEvent, Location

_FAIL = re.compile(r"^\s*\u25cf\s+(?P<name>.+?)(?:\s+\u203a\s+(?P<sub>.+))?$")
_EXPECTED = re.compile(r"^\s*Expected:\s*(?P<v>.+)$")
_RECEIVED = re.compile(r"^\s*Received:\s*(?P<v>.+)$")
_AT = re.compile(r"^\s*at\s+(?:Object\.\S+\s+)?\(?(?P<path>[^\s():]+):(?P<line>\d+):(?P<col>\d+)\)?")


class JestParser(Parser):
    def __init__(self) -> None:
        super().__init__("jest", "test", priority=15)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_FAIL.match(l) for l in lines) and any(_EXPECTED.match(l) or _RECEIVED.match(l) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        out: List[DiagnosticEvent] = []
        identity = ""
        expected = actual = None
        loc = Location()
        for index, raw in enumerate(lines):
            m = _FAIL.match(raw)
            if m:
                if identity:
                    out.append(_event(identity, expected, actual, loc, index))
                identity = (m.group("name") + (" \u203a " + m.group("sub") if m.group("sub") else "")).strip()
                expected = actual = None
                loc = Location()
                continue
            if not identity:
                continue
            exp = _EXPECTED.match(raw)
            if exp:
                expected = exp.group("v").strip()
                continue
            rec = _RECEIVED.match(raw)
            if rec:
                actual = rec.group("v").strip()
                continue
            at = _AT.match(raw)
            if at and not loc.path:
                loc = Location(at.group("path"), int(at.group("line")), int(at.group("col")))
        if identity:
            out.append(_event(identity, expected, actual, loc, len(lines)))
        return out


def _event(identity: str, expected, actual, loc: Location, index: int) -> DiagnosticEvent:
    return DiagnosticEvent("jest", "test", identity, FAIL, "", expected, actual, loc,
                           kind="test_failure", test_id=identity, byte_range=(index, index + 1))
