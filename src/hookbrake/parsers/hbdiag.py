"""The canonical HookBrake diagnostic rendering, and its parser.

The renderer and this parser exist as a pair so a rendered candidate can be read back: `parse(render(events))` must
produce the same facts as `parse(original)`. That round trip is what makes information-preservation verification
independent of the renderer's own opinion, because the candidate is checked by re-parsing its own bytes.

Line forms:

    [hbdiag] <status> <tool> id=<identity> e=<expected> a=<actual> at=<location> | <message>
    [hbdiag] <status> <tool> share=<template> :: <identity> e=.. a=.. at=..; <identity> e=.. a=.. at=..

The grouped form expands back into one event per member, so multiplicity and order survive the round trip.
"""

from __future__ import annotations

import re
from typing import List, Sequence

from .base import Parser
from .events import ERROR, FAIL, WARN, DiagnosticEvent, Location

PREFIX = "[hbdiag]"
_STATUS = {FAIL: FAIL, "error": ERROR, "warn": WARN}
_SINGLE = re.compile(r"^\[hbdiag\]\s+(?P<status>\w+)\s+(?:(?P<tool>[a-z][a-z-]*) )?id=(?P<id>\S*)\s+e=(?P<e>\S*)"
                     r"\s+a=(?P<a>\S*)\s+at=(?P<at>\S*)\s*\|\s*(?P<msg>.*)$")
_GROUP = re.compile(r"^\[hbdiag\]\s+(?P<status>\w+)\s+(?:(?P<tool>[a-z][a-z-]*) )?share=(?P<template>.*?)\s+::\s+"
                    r"(?P<members>.*)$")
_MEMBER = re.compile(r"(?P<id>[^;]*?)\s+e=(?P<e>[^;\s]*)\s+a=(?P<a>[^;\s]*)\s+at=(?P<at>[^;\s]*)\s*(?:;|$)")


def _loc(text: str) -> Location:
    if text in ("", "-"):
        return Location()
    path, _, rest = text.rpartition(":")
    if not path:
        return Location(text)
    line, _, col = rest.partition(":")
    try:
        return Location(path, int(line), int(col or 0))
    except ValueError:
        return Location(text)


def _val(v) -> str:
    return "-" if v in (None, "") else str(v).replace(" ", "\u00b7")


def _un(v: str) -> str:
    return "" if v in ("-", "") else v.replace("\u00b7", " ").strip()


def render_line(ev: DiagnosticEvent) -> str:
    return (f"{PREFIX} {ev.status} {ev.tool} id={_val(ev.identity)} e={_val(ev.expected)} a={_val(ev.actual)} "
            f"at={_val(ev.location.render())} | {ev.message}")


def render_group_line(status: str, tool: str, template: str, members: Sequence[DiagnosticEvent]) -> str:
    parts = [f"{m.identity or '-'} e={_val(m.expected)} a={_val(m.actual)} at={_val(m.location.render())}"
             for m in members]
    return f"{PREFIX} {status} {tool} share={template} :: " + "; ".join(parts)


class HbDiagParser(Parser):
    def __init__(self) -> None:
        super().__init__("hookbrake", "test", priority=1)

    def detect(self, lines: Sequence[str]) -> bool:
        return any(l.startswith(PREFIX) for l in lines)

    def parse(self, lines: Sequence[str]) -> List[DiagnosticEvent]:
        out: List[DiagnosticEvent] = []
        for raw in lines:
            line = raw.rstrip()
            single = _SINGLE.match(line)
            if single:
                out.append(DiagnosticEvent(
                    single.group("tool") or "hookbrake", "test", _un(single.group("id")),
                    _STATUS.get(single.group("status"), FAIL),
                    single.group("msg"), _un(single.group("e")), _un(single.group("a")),
                    _loc(_un(single.group("at"))), kind="test_failure"))
                continue
            group = _GROUP.match(line)
            if group:
                status = _STATUS.get(group.group("status"), FAIL)
                for m in _MEMBER.finditer(group.group("members") + ";"):
                    out.append(DiagnosticEvent(
                        group.group("tool") or "hookbrake", "test", _un(m.group("id")), status,
                        group.group("template"),
                        _un(m.group("e")), _un(m.group("a")), _loc(_un(m.group("at"))), kind="test_failure"))
        return out
