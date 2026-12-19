"""git: merge conflicts, failed operations and rejected pushes, which are not build diagnostics."""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import ERROR, DiagnosticEvent, Location

_CONFLICT = re.compile(r"^CONFLICT \((?P<kind>[^)]+)\):\s*(?P<msg>.*)$")
_REJECTED = re.compile(r"^!\s*\[rejected\]\s*(?P<msg>.*)$")
_ERROR = re.compile(r"^(?P<sev>error|fatal):\s*(?P<msg>.*)$")


class GitParser(Parser):
    def __init__(self) -> None:
        super().__init__("git", "vcs", priority=40)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_CONFLICT.match(l.strip()) or _REJECTED.match(l.strip()) or _ERROR.match(l.strip())
                   for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        out: List[DiagnosticEvent] = []
        for index, raw in enumerate(lines):
            line = raw.strip()
            conflict = _CONFLICT.match(line)
            if conflict:
                path = conflict.group("msg").split(" in ")[-1].strip()
                out.append(DiagnosticEvent("git", "vcs", conflict.group("kind"), ERROR, conflict.group("msg"),
                                           location=Location(path), kind="git", byte_range=(index, index + 1)))
                continue
            rejected = _REJECTED.match(line)
            if rejected:
                out.append(DiagnosticEvent("git", "vcs", "push-rejected", ERROR, rejected.group("msg"),
                                           kind="git", byte_range=(index, index + 1)))
                continue
            err = _ERROR.match(line)
            if err:
                out.append(DiagnosticEvent("git", "vcs", err.group("sev"), ERROR, err.group("msg"),
                                           kind="git", byte_range=(index, index + 1)))
        return out
