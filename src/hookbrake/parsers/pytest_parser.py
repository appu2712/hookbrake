"""pytest: failure blocks, short summary, verbose form.

pytest prints one failure twice (a block with the assertion and location, and a summary line). The block is the richer
record, so the summary is merged into it rather than kept as a second event.
"""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser, comparison
from .events import FAIL, DiagnosticEvent, Location

_HEADER = re.compile(r"^_{3,}\s+(.+?)\s+_{3,}$")
_SUMMARY = re.compile(r"^FAILED\s+(\S+?)(?:\s+-\s+(.*))?$")
_VERBOSE = re.compile(r"^(\S+::\S+)\s+FAILED\b(?:\s+\[\s*\d+%\])?\s*$")
_E = re.compile(r"^E\s+(.*)$")
_LOC = re.compile(r"^(\S+?):(\d+):\s+\w*(?:Error|Exception)\b")
_DETAIL = re.compile(r"^>\s+(.*)$")


def _block_event(identity: str, detail: List[str], loc: Location, offset: int) -> DiagnosticEvent:
    """The `E` line is pytest's own rendering of the failure, so it wins over the `>` source line above it."""
    message = ""
    expected = actual = ""
    assertion = ""
    for line in detail:
        if not line:
            continue
        left, _op, right = comparison(line)
        if left:
            expected, actual, assertion, message = right, left, line, line
    if not message and detail:
        message = next((d for d in detail if d), "")
    return DiagnosticEvent("pytest", "test", identity, FAIL, message,
                           expected or None, actual or None, loc,
                           kind="test_failure", test_id=identity, assertion=assertion,
                           byte_range=(offset, offset + 1))


class PytestParser(Parser):
    def __init__(self) -> None:
        super().__init__("pytest", "test", priority=10)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(_HEADER.match(l.strip()) or _SUMMARY.match(l.strip()) or _VERBOSE.match(l.strip())
                   for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        events: List[DiagnosticEvent] = []
        identity = ""
        detail: List[str] = []
        loc = Location()
        for index, raw in enumerate(lines):
            line = raw.rstrip()
            header = _HEADER.match(line.strip())
            if header:
                if identity:
                    events.append(_block_event(identity, detail, loc, index))
                identity, detail, loc = header.group(1), [], Location()
                continue
            verbose = _VERBOSE.match(line.strip())
            if verbose:
                events.append(DiagnosticEvent("pytest", "test", verbose.group(1), FAIL, "",
                                              kind="test_failure", test_id=verbose.group(1)))
                continue
            summary = _SUMMARY.match(line.strip())
            if summary:
                if identity:
                    events.append(_block_event(identity, detail, loc, index))
                    identity, detail, loc = "", [], Location()
                msg = (summary.group(2) or "").strip()
                left, _op, right = comparison(msg)
                events.append(DiagnosticEvent("pytest", "test", summary.group(1), FAIL, msg,
                                              right or None, left or None, kind="test_failure",
                                              test_id=summary.group(1), assertion=msg if left else ""))
                continue
            e_line = _E.match(line)
            if e_line:
                detail.append(e_line.group(1).strip())
                continue
            d_line = _DETAIL.match(line)
            if d_line:
                detail.append(d_line.group(1).strip())
                continue
            locm = _LOC.match(line.strip())
            if locm and identity:
                loc = Location(locm.group(1), int(locm.group(2)))
        if identity:
            events.append(_block_event(identity, detail, loc, len(lines)))
        return _merge_summary(events)


def _merge_summary(events: Sequence[DiagnosticEvent]) -> List[DiagnosticEvent]:
    """Drop a summary event whose node id ends with a block's identity; the block carries more."""
    blocks = [e for e in events if e.location.path]
    out = list(blocks)
    for ev in events:
        if ev in blocks:
            continue
        twin = next((b for b in blocks if b.identity and ev.identity.endswith(b.identity)), None)
        if twin is None:
            out.append(ev)
    return out
