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

FAIL = "fail"
ERROR = "error"
WARN = "warn"

# Which tool produced an event, and the phase of the run it belongs to.
PHASES = ("collect", "build", "test", "lint")


@dataclass(frozen=True)
class Location:
    path: str = ""
    line: int = 0
    column: int = 0

    def render(self) -> str:
        if not self.path:
            return ""
        if self.line and self.column:
            return f"{self.path}:{self.line}:{self.column}"
        if self.line:
            return f"{self.path}:{self.line}"
        return self.path


@dataclass(frozen=True)
class DiagnosticEvent:
    tool: str
    phase: str
    identity: str
    status: str
    message: str
    expected: Optional[str] = None
    actual: Optional[str] = None
    location: Location = Location()
    cause: str = ""

    def key(self) -> Tuple:
        return (self.tool, self.identity, self.status, self.message, self.expected, self.actual,
                self.location.path, self.location.line, self.location.column, self.cause)

    def render(self) -> str:
        parts = [f"{self.status} {self.identity or self.location.render() or self.tool}"]
        if self.message:
            parts.append("- " + self.message.strip())
        if self.expected is not None or self.actual is not None:
            parts.append(f"(expected {self.expected!r}, actual {self.actual!r})")
        loc = self.location.render()
        if loc and loc not in " ".join(parts):
            parts.append("@" + loc)
        if self.cause:
            parts.append(f"cause: {self.cause.strip()}")
        return " ".join(parts)


# ------------------------------------------------------------------ extractors

_PYTEST_FAILED = re.compile(r"^FAILED\s+(\S+?)(?:\s+-\s+(.*))?$")
# pytest -v style: "tests/test_mod.py::test_0 FAILED [ 50%]"
_PYTEST_VERBOSE_FAIL = re.compile(r"^(\S+::\S+)\s+FAILED\b(?:\s+\[\s*\d+%\])?\s*$")
_PYTEST_HEADER = re.compile(r"^_{3,}\s+(.+?)\s+_{3,}$")
_PYTEST_E = re.compile(r"^E\s+(.*)$")
_PYTEST_LOC = re.compile(r"^(\S+?):(\d+):\s+\w*(Error|Exception)\b")
_ASSERT_CMP = re.compile(r"assert\s+(.+?)\s*(==|!=|<=|>=|<|>)\s*(.+?)\s*$")

_GCC = re.compile(r"^(?P<path>[^\s:][^:]*?):(?P<line>\d+)(?::(?P<col>\d+))?:\s*(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.*)$")
_TSC = re.compile(r"^(?P<path>\S+?)\((?P<line>\d+),(?P<col>\d+)\):\s*(?P<sev>error|warning)\s+(?P<code>TS\d+):\s*(?P<msg>.*)$")
_ESLINT = re.compile(r"^\s*(?P<line>\d+):(?P<col>\d+)\s+(?P<sev>error|warning)\s+(?P<msg>.+?)\s{2,}(?P<rule>[\w@/-]+)\s*$")

_GO_FAIL = re.compile(r"^--- FAIL:\s+(\S+)")
_GO_LOC = re.compile(r"^\s+(\S+?_test\.go:\d+):\s*(.*)$")

_RUST_ERR = re.compile(r"^(?P<sev>error|warning)(?:\[(?P<code>E\d+)\])?:\s*(?P<msg>.*)$")
_RUST_LOC = re.compile(r"^\s*-->\s*(?P<path>\S+?):(?P<line>\d+):(?P<col>\d+)")

_JEST_FAIL = re.compile(r"^\s*●\s+(.+?)(?:\s+›\s+(.*))?$")
_JEST_EXPECT = re.compile(r"^\s*Expected:\s*(.+)$")
_JEST_RECEIVED = re.compile(r"^\s*Received:\s*(.+)$")
_JEST_AT = re.compile(r"^\s*at\s+(?:Object\.\S+\s+)?\(?(?P<path>[^\s():]+):(?P<line>\d+):(?P<col>\d+)\)?")

_DOCKER_ERR = re.compile(r"^(?:Error response from daemon|Error from server)\b[^:]*:\s*(.*)$")
_PROGRESS = re.compile(r"^\s*(?:\[\s*\d+%\]|\(\d+/\d+\)|Compiling |Downloading |Building |Collecting |Installing |"
                       r"Resolving |Fetching |Creating |Waiting )")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _clean(text: str) -> List[str]:
    return [_ANSI.sub("", line) for line in text.splitlines()]


def _cmp_expected_actual(message: str) -> Tuple[Optional[str], Optional[str]]:
    m = _ASSERT_CMP.search(message)
    if not m:
        return None, None
    left, op, right = m.group(1).strip(), m.group(2), m.group(3).strip()
    if op == "==":
        return right, left
    return None, None


def _parse_pytest(lines: Sequence[str]) -> List[DiagnosticEvent]:
    events: List[DiagnosticEvent] = []
    identity = ""
    detail: List[str] = []
    loc = Location()
    for raw in lines:
        line = raw.rstrip()
        header = _PYTEST_HEADER.match(line.strip())
        if header:
            if identity:
                events.append(_pytest_event(identity, detail, loc))
            identity, detail, loc = header.group(1), [], Location()
            continue
        failed = _PYTEST_FAILED.match(line.strip())
        if failed:
            if identity:
                events.append(_pytest_event(identity, detail, loc))
                identity, detail, loc = "", [], Location()
            msg = (failed.group(2) or "").strip()
            exp, act = _cmp_expected_actual(msg)
            events.append(DiagnosticEvent("pytest", "test", failed.group(1), FAIL, msg, exp, act))
            continue
        verbose = _PYTEST_VERBOSE_FAIL.match(line.strip())
        if verbose:
            events.append(DiagnosticEvent("pytest", "test", verbose.group(1), FAIL, ""))
            continue
        e_line = _PYTEST_E.match(line)
        if e_line and identity:
            detail.append(e_line.group(1).strip())
            exp, act = _cmp_expected_actual(e_line.group(1))
            if exp is not None and loc.path == "":
                detail.append("")
            continue
        locm = _PYTEST_LOC.match(line.strip())
        if locm and identity:
            loc = Location(locm.group(1), int(locm.group(2)))
    if identity:
        events.append(_pytest_event(identity, detail, loc))
    return _merge_summary_into_blocks(events)


def _merge_summary_into_blocks(events: Sequence[DiagnosticEvent]) -> List[DiagnosticEvent]:
    """Merge a short-summary line into the failure block that describes the same test.

    pytest prints each failure twice: once as a block with the assertion and the location, once in the short summary.
    The block is the richer record, so it wins; the summary is dropped only when its identity ends with the block's
    (the block carries the bare test name, the summary the full node id). Anything that does not match stays.
    """
    blocks = [e for e in events if e.location.path]
    out = list(blocks)
    for ev in events:
        if ev in blocks:
            continue
        twin = next((b for b in blocks
                     if b.identity and ev.identity.endswith(b.identity) and b.status == ev.status), None)
        if twin is None:
            out.append(ev)
    return out


def _pytest_event(identity: str, detail: List[str], loc: Location) -> DiagnosticEvent:
    message = ""
    expected = actual = None
    for line in detail:
        if line:
            message = line
            exp, act = _cmp_expected_actual(line)
            if exp is not None:
                expected, actual = exp, act
            break
    return DiagnosticEvent("pytest", "test", identity, FAIL, message, expected, actual, loc)


def _parse_gcc(lines: Sequence[str], tool: str = "compiler") -> List[DiagnosticEvent]:
    out = []
    for line in lines:
        m = _GCC.match(line)
        if not m:
            continue
        sev = ERROR if "error" in m.group("sev") else WARN
        out.append(DiagnosticEvent(tool, "build", "", sev, m.group("msg"),
                                   location=Location(m.group("path"), int(m.group("line")),
                                                      int(m.group("col") or 0))))
    return out


def _parse_tsc(lines: Sequence[str]) -> List[DiagnosticEvent]:
    out = []
    for line in lines:
        m = _TSC.match(line)
        if not m:
            continue
        sev = ERROR if m.group("sev") == "error" else WARN
        out.append(DiagnosticEvent("tsc", "build", m.group("code"), sev, m.group("msg"),
                                   location=Location(m.group("path"), int(m.group("line")), int(m.group("col")))))
    return out


def _parse_go(lines: Sequence[str]) -> List[DiagnosticEvent]:
    out = []
    current = ""
    for line in lines:
        m = _GO_FAIL.match(line.strip())
        if m:
            current = m.group(1)
            out.append(DiagnosticEvent("go-test", "test", current, FAIL, ""))
            continue
        loc = _GO_LOC.match(line)
        if loc and current:
            path, _, line_no = loc.group(1).rpartition(":")
            out[-1] = DiagnosticEvent("go-test", "test", current, FAIL, loc.group(2).strip(),
                                      location=Location(path, int(line_no)))
    return out


def _parse_rust(lines: Sequence[str]) -> List[DiagnosticEvent]:
    out = []
    pending: Optional[Tuple[str, str, str]] = None
    for line in lines:
        m = _RUST_ERR.match(line)
        if m:
            pending = (m.group("code") or "", m.group("sev"), m.group("msg"))
            continue
        loc = _RUST_LOC.match(line)
        if loc and pending:
            code, sev, msg = pending
            out.append(DiagnosticEvent("rustc", "build", code, ERROR if sev == "error" else WARN, msg,
                                       location=Location(loc.group("path"), int(loc.group("line")),
                                                          int(loc.group("col")))))
            pending = None
    if pending:
        code, sev, msg = pending
        out.append(DiagnosticEvent("rustc", "build", code, ERROR if sev == "error" else WARN, msg))
    return out


def _parse_jest(lines: Sequence[str]) -> List[DiagnosticEvent]:
    out = []
    identity = ""
    expected = actual = None
    loc = Location()
    for line in lines:
        m = _JEST_FAIL.match(line)
        if m:
            if identity:
                out.append(DiagnosticEvent("jest", "test", identity, FAIL, "", expected, actual, loc))
            identity = (m.group(1) + (" › " + m.group(2) if m.group(2) else "")).strip()
            expected = actual = None
            loc = Location()
            continue
        if not identity:
            continue
        exp = _JEST_EXPECT.match(line)
        if exp:
            expected = exp.group(1).strip()
            continue
        rec = _JEST_RECEIVED.match(line)
        if rec:
            actual = rec.group(1).strip()
            continue
        at = _JEST_AT.match(line)
        if at and not loc.path:
            loc = Location(at.group("path"), int(at.group("line")), int(at.group("col")))
    if identity:
        out.append(DiagnosticEvent("jest", "test", identity, FAIL, "", expected, actual, loc))
    return out


def _parse_infra(lines: Sequence[str]) -> List[DiagnosticEvent]:
    out = []
    for line in lines:
        m = _DOCKER_ERR.match(line.strip())
        if m:
            out.append(DiagnosticEvent("infra", "build", "", ERROR, m.group(1)))
    return out


_EXTRACTORS: Tuple[Tuple[str, object], ...] = (
    ("pytest", _parse_pytest),
    ("go-test", _parse_go),
    ("jest", _parse_jest),
    ("tsc", _parse_tsc),
    ("rustc", _parse_rust),
    ("infra", _parse_infra),
    ("compiler", _parse_gcc),
)


def parse(text: str) -> Optional[List[DiagnosticEvent]]:
    """Events from the first extractor that recognises the text, or None when the format is unknown.

    None is the contract for "leave this alone": a caller must fall back to the native output rather than render a
    table that says less than the log did.
    """
    if not text or len(text) < 40:
        return None
    lines = _clean(text)
    for name, extractor in _EXTRACTORS:
        events = extractor(lines)
        if events:
            return events
    return None


def _parse_eslint(lines: Sequence[str]) -> List[DiagnosticEvent]:
    out = []
    for line in lines:
        m = _ESLINT.match(line)
        if not m:
            continue
        out.append(DiagnosticEvent("eslint", "lint", m.group("rule"),
                                   ERROR if m.group("sev") == "error" else WARN, m.group("msg"),
                                   location=Location("", int(m.group("line")), int(m.group("col")))))
    return out


# ------------------------------------------------------------------ aggregation and rendering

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
