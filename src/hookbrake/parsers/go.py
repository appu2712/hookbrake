"""go test: failing tests with their output lines and locations."""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import FAIL, DiagnosticEvent, Location

_FAIL = re.compile(r"^--- FAIL:\s+(?P<name>\S+)")
_LOC = re.compile(r"^\s+(?P<path>\S+?_test\.go):(?P<line>\d+):\s*(?P<msg>.*)$")
_GO_LINE = re.compile(r"^(?P<path>\S+?_test\.go):(?P<line>\d+)$")
_PANIC = re.compile(r"^panic:\s+(?P<msg>.*)$")


class GoParser(Parser):
    def __init__(self) -> None:
        super().__init__("go-test", "test", priority=25)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_FAIL.match(l.strip()) or _PANIC.match(l.strip()) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        events: List[DiagnosticEvent] = []
        current = ""
        for raw in lines:
            line = raw.rstrip()
            m = _FAIL.match(line.strip())
            if m:
                current = m.group("name")
                events.append(DiagnosticEvent("go-test", "test", current, FAIL, "",
                                              kind="test_failure", test_id=current))
                continue
            loc = _LOC.match(line)
            if loc and current and events:
                events[-1] = DiagnosticEvent("go-test", "test", current, FAIL, loc.group("msg").strip(),
                                             location=Location(loc.group("path"), int(loc.group("line"))),
                                             kind="test_failure", test_id=current)
                continue
            panic = _PANIC.match(line.strip())
            if panic:
                events.append(DiagnosticEvent("go-test", "test", "", "error", panic.group("msg").strip(),
                                              kind="runtime_error"))
        return events
