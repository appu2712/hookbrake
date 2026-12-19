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
#: A location with a message and no severity word. This is the shape of a Go build diagnostic
#: ("cmd/report/main.go:42:3: unused variable total"), which is why cohort 5's 45 compile errors were invisible: the
#: fallback demanded a severity word, the toolchain does not print one, and the gate then refused every payload that
#: dropped them. Lower confidence than a severity-bearing line, and a distinct kind, so nothing downstream mistakes it
#: for a stronger claim.
_LOCATION_ONLY = re.compile(r"^(?P<path>[^\s:][^:]*?\.\w{1,6}):(?P<line>\d+)(?::(?P<col>\d+))?:\s+"
                            r"(?P<msg>\S.*)$")
_INFRA = re.compile(r"^(?:Error response from daemon|Error from server)\b[^:]*:\s*(?P<msg>.*)$")


class GenericParser(Parser):
    def __init__(self) -> None:
        super().__init__("generic", "build", priority=900)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_GENERIC.match(l.rstrip()) or _INFRA.match(l.strip()) or _LOCATION_ONLY.match(l.strip())
                   for l in lines)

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
                bare = _LOCATION_ONLY.match(line.strip())
                if bare and bare.group("msg").strip():
                    out.append(DiagnosticEvent("generic", "build", "", ERROR, bare.group("msg").strip(),
                                               location=Location(bare.group("path"), int(bare.group("line")),
                                                                 int(bare.group("col") or 0)),
                                               kind="location_only", confidence=0.35,
                                               byte_range=(index, index + 1)))
                continue
            sev = m.group("sev").lower()
            status = ERROR if sev in ("error", "failed") else WARN
            out.append(DiagnosticEvent("generic", "build", "", status, m.group("msg"),
                                       location=Location(m.group("path"), int(m.group("line")),
                                                          int(m.group("col") or 0)),
                                       kind="compile_error" if status == ERROR else "warning",
                                       confidence=0.5, byte_range=(index, index + 1)))
        return out
