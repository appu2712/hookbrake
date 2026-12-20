"""tsc: typed errors with file(line,col) positions and error codes."""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import ERROR, WARN, DiagnosticEvent, Location

_TSC = re.compile(r"^(?P<path>\S+?)\((?P<line>\d+),(?P<col>\d+)\):\s*(?P<sev>error|warning)\s+"
                  r"(?P<code>TS\d+):\s*(?P<msg>.*)$")


class TypeScriptParser(Parser):
    def __init__(self) -> None:
        super().__init__("tsc", "build", priority=35)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_TSC.match(l.strip()) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        out = []
        for index, raw in enumerate(lines):
            m = _TSC.match(raw.strip())
            if not m:
                continue
            out.append(DiagnosticEvent(
                "tsc", "build", m.group("code"), ERROR if m.group("sev") == "error" else WARN, m.group("msg"),
                location=Location(m.group("path"), int(m.group("line")), int(m.group("col"))),
                kind="compile_error" if m.group("sev") == "error" else "warning", code=m.group("code"),
                byte_range=(index, index + 1)))
        return out
