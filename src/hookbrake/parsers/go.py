"""go test and go build: failing tests with their output lines and locations, and build diagnostics.

The build half was missing, and that is the root of cohort 5: `go build` prints `path:line:col: message` with no
severity word, this parser claimed the output on the strength of the test lines and ignored the build lines entirely,
and the completeness gate then refused every payload that dropped them. The gate was right; the parser was blind.
"""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import FAIL, DiagnosticEvent, Location

_FAIL = re.compile(r"^--- FAIL:\s+(?P<name>\S+)")
_LOC = re.compile(r"^\s+(?P<path>\S+?_test\.go):(?P<line>\d+):\s*(?P<msg>.*)$")
_GO_LINE = re.compile(r"^(?P<path>\S+?_test\.go):(?P<line>\d+)$")
_PANIC = re.compile(r"^panic:\s+(?P<msg>.*)$")
#: `FAIL\tgithub.com/acme/internal/window\t0.14s` - the package-level execution outcome. Item 5 asks for execution
#: outcomes to be verified, and this is the one `go test` prints when a package fails: without it a render can show
#: every failing test and still lose the fact that the package itself failed.
_PKG_FAIL = re.compile(r"^FAIL\s+(?P<pkg>\S+)\s+(?P<dur>[\d.]+s)\s*$")
#: `cmd/report/main.go:42:3: unused variable total` - a build diagnostic, no severity word, column optional.
_BUILD = re.compile(r"^(?P<path>[\w./\\-]+\.go):(?P<line>\d+)(?::(?P<col>\d+))?:\s+(?P<msg>\S.*)$")


class GoParser(Parser):
    def __init__(self) -> None:
        super().__init__("go-test", "test", priority=25)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_FAIL.match(l.strip()) or _PANIC.match(l.strip()) or _BUILD.match(l.strip())
                   or _PKG_FAIL.match(l.strip()) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        events: List[DiagnosticEvent] = []
        current = ""
        for index, raw in enumerate(lines):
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
            build = _BUILD.match(line.strip())
            if build and (build.group("col") or not current):
                events.append(DiagnosticEvent("go-test", "build", "", "error", build.group("msg").strip(),
                                              location=Location(build.group("path"), int(build.group("line")),
                                                                int(build.group("col") or 0)),
                                              kind="compile_error", confidence=0.7,
                                              byte_range=(index, index + 1)))
                continue
            pkg = _PKG_FAIL.match(line.strip())
            if pkg:
                events.append(DiagnosticEvent("go-test", "test", pkg.group("pkg"), FAIL,
                                              f"package failed in {pkg.group('dur')}",
                                              kind="package_failure", confidence=1.0,
                                              byte_range=(index, index + 1)))
                continue
            panic = _PANIC.match(line.strip())
            if panic:
                events.append(DiagnosticEvent("go-test", "test", "", "error", panic.group("msg").strip(),
                                              kind="runtime_error"))
        return events
