"""Python tracebacks: the exception, its chain, and the frames that led to it."""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import ERROR, DiagnosticEvent, Frame, Location

_FILE = re.compile(r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+)(?:, in (?P<fn>.+))?$')
_EXC = re.compile(r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit))\b:?\s*(?P<msg>.*)$")
_CHAIN = re.compile(r"^(?:The above exception was the direct cause|During handling of the above exception)")


class PythonTracebackParser(Parser):
    def __init__(self) -> None:
        super().__init__("python", "test", priority=20)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(l.strip() == "Traceback (most recent call last):" or _EXC.match(l.strip()) for l in lines) \
            and any(_FILE.match(l) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        events: List[DiagnosticEvent] = []
        frames: List[Frame] = []
        text_line = ""
        cause = ""
        for index, raw in enumerate(lines):
            line = raw.rstrip()
            if _CHAIN.match(line.strip()):
                cause = line.strip()
                continue
            m = _FILE.match(line)
            if m:
                frames.append(Frame(m.group("path"), int(m.group("line")), (m.group("fn") or "").strip()))
                text_line = ""
                continue
            if frames and line.strip() and not line.startswith(" ") is False and not line.startswith((" ", "\t")):
                pass
            if frames and line.startswith("    ") and line.strip():
                last = frames[-1]
                frames[-1] = Frame(last.path, last.line, last.function, line.strip())
                continue
            exc = _EXC.match(line.strip())
            if exc:
                last = frames[-1] if frames else Frame()
                events.append(DiagnosticEvent(
                    "python", "test", exc.group("type"), ERROR, exc.group("msg").strip(),
                    location=Location(last.path, last.line), cause=cause,
                    kind="runtime_error", code=exc.group("type"), frames=tuple(frames),
                    byte_range=(index, index + 1)))
                frames = []
                cause = ""
        return events
