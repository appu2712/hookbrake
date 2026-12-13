"""gcc and clang: file:line:col: severity: message, including notes that belong to the error above."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import List, Sequence

from .base import Parser
from .events import ERROR, WARN, DiagnosticEvent, Location

_LINE = re.compile(r"^(?P<path>[^\s:][^:]*?):(?P<line>\d+)(?::(?P<col>\d+))?:\s*"
                   r"(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*)$")


class GccParser(Parser):
    def __init__(self, name: str = "gcc") -> None:
        super().__init__(name, "build", priority=60)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_LINE.match(l) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        out: List[DiagnosticEvent] = []
        for index, raw in enumerate(lines):
            m = _LINE.match(raw.rstrip())
            if not m:
                continue
            sev = m.group("sev")
            if sev == "note":
                if out:
                    out[-1] = replace(out[-1], cause=m.group("msg").strip())
                continue
            status = ERROR if "error" in sev else WARN
            out.append(DiagnosticEvent(self.name, "build", "", status, m.group("msg"),
                                       location=Location(m.group("path"), int(m.group("line")),
                                                          int(m.group("col") or 0)),
                                       kind="compile_error" if status == ERROR else "warning",
                                       byte_range=(index, index + 1)))
        return out


class ClangParser(GccParser):
    def __init__(self) -> None:
        super().__init__("clang")
