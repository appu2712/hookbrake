"""rustc and cargo diagnostics: error codes, primary spans, rendered source lines."""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import ERROR, WARN, DiagnosticEvent, Excerpt, Location

_ERR = re.compile(r"^(?P<sev>error|warning)(?:\[(?P<code>E\d+)\])?:\s*(?P<msg>.*)$")
_SPAN = re.compile(r"^\s*-->\s*(?P<path>\S+?):(?P<line>\d+):(?P<col>\d+)")
#: `src/main.rs:4:9: error[E0308]: mismatched types` - rustc's `--message-format short`, which CI uses constantly and
#: which this parser extracted nothing from. The full format's arrow span carries the same location, so the two forms
#: describe one diagnostic in two shapes and both must be read.
_SHORT = re.compile(r"^(?P<path>[\w./\\-]+\.\w{1,6}):(?P<line>\d+):(?P<col>\d+):\s*"
                    r"(?P<sev>error|warning)(?:\[(?P<code>E\d+)\])?:\s*(?P<msg>.*)$")
_SRC = re.compile(r"^\s*\|\s*(?:\d+\s*\|)?\s*(?P<text>\S.*)$")
_CARGO_TEST = re.compile(r"^test\s+(?P<name>\S+)\s+\.\.\.\s+(?P<result>FAILED|ok)")


class RustcParser(Parser):
    def __init__(self) -> None:
        super().__init__("rustc", "build", priority=30)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_ERR.match(l.strip()) or _CARGO_TEST.match(l.strip()) or _SHORT.match(l.strip())
                   for l in lines)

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
            short = _SHORT.match(line.strip())
            if short:
                if pending:
                    events.append(_event(pending, excerpts, index))
                    pending, excerpts = None, []
                sev = short.group("sev")
                events.append(DiagnosticEvent(
                    "rustc", "build", short.group("code") or "", ERROR if sev == "error" else WARN,
                    short.group("msg").strip(),
                    location=Location(short.group("path"), int(short.group("line")), int(short.group("col"))),
                    kind="compile_error" if sev == "error" else "warning", code=short.group("code") or "",
                    byte_range=(index, index + 1)))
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
