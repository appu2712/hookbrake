"""The fallback: path:line: severity: message, when no tool-specific parser claimed the output.

A generic match is a weaker claim than a parsed structure, so its events carry lower confidence. It exists so an
unrecognised tool still produces something useful, and `parsers.parse` reports the confidence it got.
"""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import ERROR, WARN, DiagnosticEvent, Location

_GENERIC = re.compile(r"^(?P<path>[^\s:][^:]*?):(?P<line>\d+)(?::(?P<col>\d+))?[:\s]\s*"
                      r"(?P<sev>error|ERROR|warning|WARNING|failed|FAILED)\b:?\s*(?P<msg>.*)$")
_INFRA = re.compile(r"^(?:Error response from daemon|Error from server)\b[^:]*:\s*(?P<msg>.*)$")


class GenericParser(Parser):
    def __init__(self) -> None:
        super().__init__("generic", "build", priority=900)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_GENERIC.match(l.rstrip()) or _INFRA.match(l.strip()) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        out: List[DiagnosticEvent] = []
        for index, raw in enumerate(lines):
            line = raw.rstrip()
            infra = _INFRA.match(line.strip())
            if infra:
                out.append(DiagnosticEvent("infra", "build", "", ERROR, infra.group("msg"),
                                           kind="infrastructure", confidence=0.6,
                                           byte_range=(index, index + 1)))
                continue
            m = _GENERIC.match(line)
            if not m:
                continue
            sev = m.group("sev").lower()
            status = ERROR if sev in ("error", "failed") else WARN
            out.append(DiagnosticEvent("generic", "build", "", status, m.group("msg"),
                                       location=Location(m.group("path"), int(m.group("line")),
                                                          int(m.group("col") or 0)),
                                       kind="compile_error" if status == ERROR else "warning",
                                       confidence=0.5, byte_range=(index, index + 1)))
        return out
