"""rustc and cargo diagnostics: error codes, primary spans, rendered source lines."""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import ERROR, WARN, DiagnosticEvent, Excerpt, Location

_ERR = re.compile(r"^(?P<sev>error|warning)(?:\[(?P<code>E\d+)\])?:\s*(?P<msg>.*)$")
_SPAN = re.compile(r"^\s*-->\s*(?P<path>\S+?):(?P<line>\d+):(?P<col>\d+)")
_SRC = re.compile(r"^\s*\|\s*(?:\d+\s*\|)?\s*(?P<text>\S.*)$")
_CARGO_TEST = re.compile(r"^test\s+(?P<name>\S+)\s+\.\.\.\s+(?P<result>FAILED|ok)")


class RustcParser(Parser):
    def __init__(self) -> None:
        super().__init__("rustc", "build", priority=30)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_ERR.match(l.strip()) or _CARGO_TEST.match(l.strip()) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        events: List[DiagnosticEvent] = []
        pending = None
        excerpts: List[Excerpt] = []
        for index, raw in enumerate(lines):
            line = raw.rstrip()
            test = _CARGO_TEST.match(line.strip())
            if test and test.group("result") == "FAILED":
                events.append(DiagnosticEvent("cargo", "test", test.group("name"), "fail", "",
                                              kind="test_failure", test_id=test.group("name")))
                continue
            m = _ERR.match(line)
            if m:
                if pending:
                    events.append(_event(pending, excerpts, index))
                pending = (m.group("code") or "", m.group("sev"), m.group("msg"))
                excerpts = []
                continue
            span = _SPAN.match(line)
            if span and pending:
                pending = pending + (Location(span.group("path"), int(span.group("line")),
                                              int(span.group("col"))),)
                continue
            src = _SRC.match(line)
            if src and pending:
                excerpts.append(Excerpt(pending[3].path if len(pending) > 3 else "", 0, src.group("text")))
        if pending:
            events.append(_event(pending, excerpts, len(lines)))
        return events


def _event(pending, excerpts: Sequence[Excerpt], index: int) -> DiagnosticEvent:
    code, sev, msg = pending[0], pending[1], pending[2]
    loc = pending[3] if len(pending) > 3 else Location()
    return DiagnosticEvent("rustc", "build", code, ERROR if sev == "error" else WARN, msg,
                           location=loc, kind="compile_error" if sev == "error" else "warning",
                           code=code, excerpts=tuple(excerpts), byte_range=(index, index + 1))
