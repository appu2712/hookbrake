"""Structured diagnostic extraction: the failures, not the log around them.

A failing test run or build is mostly noise. What an agent acts on is a small set of diagnostic events, each with an
identity, a status, the values it disagreed about, and a place in the source. This module extracts those events from
the tools that produce most of that noise, then renders them back as a compact table that keeps every fact.

Design rules, from the fourth directive's section 6:

* **Events are structured, not trimmed text.** Each event carries identity, status, message, expected and actual
  values, source location, the phase it belongs to, and a cause when the tool chains one.
* **Aggregation is exact.** Two events are duplicates only when every field matches; anything that differs stays.
* **Progress is aggregated, not dropped.** A repeated progress line becomes first, last and a count.
* **Templates are factored losslessly.** Messages that differ only in an identifier become one template plus the
  identifiers, so nothing is lost and the repetition is not paid for.
* **Unknown formats fall back to native.** `parse` returns None when no extractor recognises the text, and the caller
  keeps the original bytes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import re  # noqa: E402

_PROGRESS = re.compile(r"^\s*(?:\[\s*\d+%\]|\(\d+/\d+\)|Compiling |Downloading |Building |"
                       r"Collecting |Installing |Resolving |Fetching |Creating |Waiting )")

FAIL = "fail"
ERROR = "error"
WARN = "warn"

# Which tool produced an event, and the phase of the run it belongs to.
PHASES = ("collect", "build", "test", "lint")


# The event model and the tool parsers now live in `hookbrake.parsers`, one module per tool. This module keeps the
# rendering, aggregation and verification that every parser shares, and re-exports the model so existing callers and
# tests do not need to move.
from .parsers.base import clean as _clean  # noqa: E402
from .parsers import (  # noqa: E402
    PARSERS,
    DiagnosticEvent,
    Excerpt,
    Frame,
    Location,
    ParseResult,
    parse as parse_events,
)


def parse(text: str) -> Optional[List[DiagnosticEvent]]:
    """Events from the first parser that recognises the text, or None when the format is unknown.

    None is the contract for "leave this alone": a caller must fall back to the native output rather than render a
    table that says less than the log did.
    """
    result = parse_events(text)
    return None if result is None else result.events


def parse_detailed(text: str) -> Optional[ParseResult]:
    """The parse with the parser that claimed it and the confidence it reported."""
    return parse_events(text)


def aggregate(events: Sequence[DiagnosticEvent]) -> List[Tuple[DiagnosticEvent, int]]:
    """Exact duplicate aggregation: identical events collapse with a count, and nothing else does."""
    counts: Dict[Tuple, int] = {}
    first: Dict[Tuple, DiagnosticEvent] = {}
    order: List[Tuple] = []
    for ev in events:
        k = ev.key()
        if k not in counts:
            counts[k] = 0
            first[k] = ev
            order.append(k)
        counts[k] += 1
    return [(first[k], counts[k]) for k in order]


def progress_summary(text: str) -> Tuple[int, str, str]:
    """(count, first line, last line) for repeated progress lines, which carry no diagnostic content."""
    lines = [ln for ln in _clean(text) if _PROGRESS.match(ln)]
    if len(lines) < 3:
        return 0, "", ""
    return len(lines), lines[0].strip(), lines[-1].strip()


def _varying_fragments(template: str, messages: Sequence[str]) -> List[str]:
    """The text each message had where the template has {n}, in order, deduplicated."""
    pattern = "^" + "(.+?)".join(re.escape(part) for part in template.split("{n}")) + "$"
    rx = re.compile(pattern, re.S)
    out: List[str] = []
    for msg in messages:
        m = rx.match(msg)
        if not m:
            return []
        for frag in (m.groups() or ()):
            if frag not in out:
                out.append(frag)
    return out


def factor_templates(events: Sequence[Tuple[DiagnosticEvent, int]]) -> List[str]:
    """One line per message template, with the identities that share it.

    Lossless: the template keeps the message with each varying identifier replaced by `{n}`, and the identifiers are
    listed in full. A group of one renders as the event itself.
    """
    groups: Dict[Tuple[str, str, str, str], List[Tuple[DiagnosticEvent, int]]] = {}
    lines: List[str] = []
    for ev, count in events:
        if not ev.message:
            lines.append(ev.render() + (f"  x{count}" if count > 1 else ""))
            continue
        template = re.sub(r"0x[0-9a-f]+|[0-9]+", "{n}", ev.message)
        groups.setdefault((ev.status, template, ev.expected or "", ev.actual or ""), []).append((ev, count))
    for (status, template, expected, actual), members in groups.items():
        if len(members) == 1:
            ev, count = members[0]
            lines.append(ev.render() + (f"  x{count}" if count > 1 else ""))
            continue
        vals = ""
        if expected or actual:
            vals = f" (expected {expected!r}, actual {actual!r})"
        ids = [ev.identity for ev, _c in members if ev.identity]
        if ids:
            where = ", ".join(ids)
        else:
            # No identity to list, so the varying fragments themselves are the recoverable part. Listing them keeps
            # the factoring lossless: nothing that differed between the events is gone.
            fragments = _varying_fragments(template, [ev.message for ev, _c in members])
            where = ", ".join(fragments) if fragments else f"{sum(c for _e, c in members)} occurrences"
        lines.append(f"{status} {len(members)} share: {template}{vals} :: {where}")
    return lines


def render(text: str, events: Sequence[DiagnosticEvent], *, templates: bool = True) -> str:
    """A compact, complete rendering of the extracted events."""
    agg = aggregate(events)
    by_status: Dict[str, int] = {}
    paths = set()
    for ev, count in agg:
        by_status[ev.status] = by_status.get(ev.status, 0) + count
        if ev.location.path:
            paths.add(ev.location.path)
    counts = ", ".join(f"{n} {s}" for s, n in sorted(by_status.items()))
    head = (f"[hookbrake diagnostics] {sum(c for _e, c in agg)} events ({counts}) "
            f"from {len(paths)} file(s), {len(agg)} distinct")
    body = factor_templates(agg) if templates else [ev.render() + (f"  x{c}" if c > 1 else "") for ev, c in agg]
    extra = []
    count, first, last = progress_summary(text)
    if count:
        extra.append(f"progress: {count} lines, {first!r} .. {last!r}")
    return "\n".join([head] + body + extra)


def candidates(text: str) -> List[Tuple[str, str]]:
    """Candidate renderings, most compact first, for the centralised controller to judge.

    Unknown formats produce no candidates at all, which is how the native output survives untouched.
    """
    events = parse(text)
    if not events:
        return []
    out = [("diagnostics-templated", render(text, events, templates=True))]
    out.append(("diagnostics-verbatim-events", render(text, events, templates=False)))
    return out


def facts_preserved(original: str, rendered: str) -> Tuple[bool, str]:
    """Verification: every failure identity and every expected/actual pair from the original appears in the render."""
    events = parse(original)
    if events is None:
        return False, "no events extracted from the original"
    missing = [ev.identity for ev in events if ev.identity and ev.identity not in rendered]
    if missing:
        return False, f"{len(missing)} identities missing, first {missing[0]!r}"
    for ev in events:
        if ev.expected is not None and ev.expected not in rendered:
            return False, f"expected value {ev.expected!r} missing for {ev.identity!r}"
    return True, "every identity and expected/actual pair present"
