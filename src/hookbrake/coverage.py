"""Extraction-coverage gate for a rendered candidate.

Why this exists, and why it is not part of the fact check: the fact check compares what the parser extracted from the
original with what it extracts from the candidate. When the parser extracts nothing for a field, there is nothing to
lose, so the fact check passes a render that shows `e=- a=- at=-` where the original carried `assert 6 == 7` at
`tests/test_x.py:42`. The failure was never in the fact check; it was that the extractor had nothing to compare.

So this gate reads the original's own text for the values a reader needs, and refuses a candidate that replaced a real
value with a placeholder or with nothing:

    a render that shows an empty or placeholder value where the original carried a real one is rejected.

It is deliberately conservative in one direction only. If the original carries no expected/actual value or no location,
the gate has nothing to defend and passes: a payload the parser legitimately cannot extract from must not be rejected on
principle, or the renderer would never be offered for the payloads it handles best.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

#: What counts as "no value" in a render: empty, or one of the placeholders the renderers use.
PLACEHOLDERS = frozenset({"", "-", "?", "n/a", "none", "null", "unknown", "…", "..."})

#: An assertion line that carries a real comparison, in the forms pytest, go test and jest emit.
_EXPECTED_ACTUAL = (
    re.compile(r"^\s*E\s+assert\s+(?P<lhs>.+?)\s*==\s*(?P<rhs>.+?)\s*$"),
    re.compile(r"^\s*E\s+AssertionError:\s*(?P<msg>\S.*)$"),
    re.compile(r"^\s*(?:Error|FAIL):\s+(?P<msg>\S.*)$"),
    re.compile(r"^\s*expected:\s*(?P<exp>.+?)\s*$", re.IGNORECASE),
    re.compile(r"^\s*actual:\s*(?P<act>.+?)\s*$", re.IGNORECASE),
)
#: A build-diagnostic line in the form every compiler and linter uses: `path:line[:col]: message`. It carries a fact -
#: a location and a message - in the same sense a test failure does, and a render that drops it has lost an error, not
#: noise. Matched from the original's own text, never from a parser's view of it, because the failure this defends
#: against is exactly a parser that never saw the line.
_BUILD_DIAGNOSTIC = re.compile(
    r"^\s*(?P<path>[\w./\\-]+\.\w{1,6}):(?P<line>\d+)(?::(?P<col>\d+))?:\s*(?P<msg>\S.*)$")

#: A location a reader can act on: file:line, or file::test.
_LOCATION = re.compile(r"([\w./\\-]+\.\w{1,5}):(\d+)|([\w./\\-]+\.\w{1,5})::([\w:\[\].-]+)")

#: A Python traceback frame. The location is inside prose (`File "x.py", line 12, in f`), so the generic location
#: pattern above never sees it, and a render that drops the frame loses the only pointer to the failure site.
_TRACEBACK_FRAME = re.compile(r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<fn>.*)$')

#: A parenthesised location, as tsc, eslint and MSVC print it: `path(line,col): message`.
_PAREN_LOCATION = re.compile(
    r"^\s*(?P<path>[\w./\\-]+\.\w{1,6})\((?P<line>\d+)(?:,(?P<col>\d+))?\):\s*(?P<msg>\S.*)$")

#: A unified-diff hunk header. Each one is a change site; a render that drops hunks without saying so has lost edits.
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@")

#: A failing test's identity, in the form pytest, jest and cargo all print. Cohort 6 found these dropped silently.
_FAILED_IDENTITY = re.compile(r"^\s*FAILED\s+(?P<id>\S+)")

#: A test runner's expected/actual pair: jest's `Expected:`/`Received:`, and the same with a qualifier.
_EXPECTED_RECEIVED = re.compile(r"^\s*(?:Expected|Received)(?:\s+\w+)?:\s*(?P<value>\S.*)$")

#: A Rust panic site and the values it compared. Cohort 6 found these dropped silently.
_PANIC_SITE = re.compile(r"panicked at\s+(?P<path>[\w./\\-]+\.\w{1,6}):(?P<line>\d+)(?::(?P<col>\d+))?")
_COMPARED_VALUE = re.compile(r"^\s*(?:left|right):\s*(?P<value>\S.*)$")


@dataclass
class Coverage:
    """What the original carried, and whether the candidate still shows it."""

    ok: bool
    reason: str
    carried_values: int = 0
    carried_locations: int = 0
    lost: List[str] = field(default_factory=list)

    @property
    def applicable(self) -> bool:
        return bool(self.carried_values or self.carried_locations)


def _value_lines(text: str) -> List[str]:
    out: List[str] = []
    for line in text.splitlines():
        for rx in _EXPECTED_ACTUAL:
            m = rx.match(line)
            if m:
                value = m.groupdict().get("lhs") or m.groupdict().get("rhs") or m.groupdict().get("msg") \
                    or m.groupdict().get("exp") or m.groupdict().get("act")
                if value and value.strip().lower() not in PLACEHOLDERS:
                    out.append(line.strip())
                break
    return out


def _build_diagnostics(text: str) -> List[str]:
    """The `path:line[:col]: message` lines the original carries, verbatim and deduplicated in order."""
    seen = set()
    out: List[str] = []
    for line in text.splitlines():
        if not _BUILD_DIAGNOSTIC.match(line):
            continue
        stripped = line.strip()
        if stripped in seen:
            continue
        seen.add(stripped)
        out.append(stripped)
    return out



def _squash(text: str) -> str:
    """Whitespace-normalised text, so a render that reflows a value still counts as carrying it."""
    return re.sub(r"\s+", " ", text)


def _value_tokens(value_line: str) -> List[str]:
    """The literals a value line carries: its numbers and quoted strings, else its longest word.

    A comparison's operands are what a reader acts on, so `assert 6 == 7` must keep both 6 and 7. A message keeps its
    longest word, which is enough to tell a carried message from a dropped one.
    """
    line = re.sub(r"^\s*[E>]\s+", "", value_line.strip())
    line = re.sub(r"^assert\s+", "", line)
    literals = re.findall(r"-?\d+(?:\.\d+)?|'[^']*'|\"[^\"]*\"", line)
    if literals:
        return [l.strip("'\"") for l in literals]
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", line)
    return [max(words, key=len)] if words else []


def _value_carried(value_line: str, rendered: str) -> bool:
    """A value is carried when every distinctive token of it still appears in the render."""
    tokens = _value_tokens(value_line)
    if not tokens:
        return False
    flat = _squash(rendered)
    return all(t in flat for t in tokens)


def _traceback_frames(text: str) -> List[str]:
    """`path:line` for every Python traceback frame, in order."""
    out: List[str] = []
    for line in text.splitlines():
        m = _TRACEBACK_FRAME.match(line)
        if m:
            out.append("%s:%s" % (m.group("path"), m.group("line")))
    return out


def _paren_diagnostics(text: str) -> List[str]:
    """`path(line,col): message` lines, the tsc/eslint/MSVC form, verbatim and deduplicated in order."""
    seen = set()
    out: List[str] = []
    for line in text.splitlines():
        if not _PAREN_LOCATION.match(line):
            continue
        stripped = line.strip()
        if stripped in seen:
            continue
        seen.add(stripped)
        out.append(stripped)
    return out


def _failed_identities(text: str) -> List[str]:
    """Failing test identities, in order and deduplicated."""
    seen, out = set(), []
    for line in text.splitlines():
        m = _FAILED_IDENTITY.match(line)
        if m and m.group("id") not in seen:
            seen.add(m.group("id"))
            out.append(m.group("id"))
    return out


def _expected_received(text: str) -> List[str]:
    """Expected/actual values from a test runner, in order and deduplicated."""
    seen, out = set(), []
    for line in text.splitlines():
        m = _EXPECTED_RECEIVED.match(line)
        if m:
            value = m.group("value").strip()
            if value and value not in seen:
                seen.add(value)
                out.append(value)
    return out


def _panic_sites(text: str) -> List[str]:
    """`path:line` for every Rust panic site."""
    return ["%s:%s" % (m.group("path"), m.group("line")) for m in _PANIC_SITE.finditer(text)]


def _compared_values(text: str) -> List[str]:
    """`left:`/`right:` values from a Rust assertion failure, deduplicated."""
    seen, out = set(), []
    for line in text.splitlines():
        m = _COMPARED_VALUE.match(line)
        if m and m.group("value").strip() not in seen:
            seen.add(m.group("value").strip())
            out.append(m.group("value").strip())
    return out


def _hunks(text: str) -> List[str]:
    """Unified-diff hunk headers, in order."""
    return [line.strip() for line in text.splitlines() if _HUNK.match(line)]



def _diagnostic_path(line: str) -> str:
    """The path a diagnostic line points at, whichever location form it uses."""
    m = _BUILD_DIAGNOSTIC.match(line) or _PAREN_LOCATION.match(line)
    return m.group("path") if m else ""


def _locations(text: str) -> List[str]:
    out: List[str] = []
    for line in text.splitlines():
        for m in _LOCATION.finditer(line):
            out.append(m.group(0))
    return out


def _placeholders_in(rendered: str) -> Dict[str, int]:
    """Count the placeholder slots a render shows: e=- a=- at=- and the key=value spellings the renderer uses."""
    counts: Dict[str, int] = {}
    for m in re.finditer(r"\b(e|a|at)=([^\s;|\]]*)", rendered):
        key, value = m.group(1), m.group(2).strip()
        if value.lower() in PLACEHOLDERS:
            counts[key] = counts.get(key, 0) + 1
    return counts


def extraction_coverage(original: str, rendered: str) -> Coverage:
    """Does the candidate still show the values and locations the original carried?

    Only what the original actually carries is defended. An original with no assertion value and no location passes, and
    says so in the reason, so a caller can tell "checked and clean" from "nothing to check".
    """
    values = _value_lines(original) + _expected_received(original) + _compared_values(original)
    locations = (_locations(original) + _traceback_frames(original) + _panic_sites(original)
                 + _failed_identities(original))
    diagnostics = _build_diagnostics(original) + _paren_diagnostics(original)
    hunks = _hunks(original)
    if not values and not locations and not diagnostics and not hunks:
        return Coverage(True, "the original carries no expected/actual value, no location, no build diagnostic and no "
                              "diff hunk, so nothing is at stake")

    placeholders = _placeholders_in(rendered)
    lost: List[str] = []
    if values:
        # A value is accounted for when the render carries it, or shows a placeholder slot for it, or says how many
        # facts it left out, or declares itself an index with a way back. A silent drop is the loss this defends.
        carried = sum(1 for v in values if _value_carried(v, rendered))
        placeholders_used = placeholders.get("e", 0) + placeholders.get("a", 0)
        disclosed = bool(re.search(r"\b\d+ (?:facts?|values?|events?) left out\b", rendered, re.I)
                         or re.search(r"index of \d+ events?\(?.*retrieve", rendered, re.I))
        if carried >= len(values):
            pass  # every value is shown, whatever the slots say
        elif placeholders_used >= len(values):
            # A placeholder where a real value was, and the value is not shown elsewhere, is a loss: the render said a
            # value was here and did not show it. This is the defect the gate was built for.
            lost.append("%d assertion value(s) in the original are placeholders in the render" % len(values))
        elif not disclosed and carried < len(values):
            lost.append("%d of %d assertion value(s) in the original are neither shown nor counted in the render"
                        % (len(values) - carried, len(values)))
    if locations:
        # A location is kept only if the render still names it; a placeholder slot or a silent drop both fail.
        kept = sum(1 for loc in locations if loc in rendered)
        if kept == 0:
            lost.append("%d location(s) in the original are absent from the render" % len(locations))
    if diagnostics:
        # A build diagnostic is a fact with a location and a message. The render keeps it either by carrying the line
        # or by naming the location and stating how many facts it left out; a silent drop is the loss this defends.
        missing = [d for d in diagnostics if d not in rendered]
        if missing:
            named = sum(1 for d in missing if _diagnostic_path(d) and _diagnostic_path(d) in rendered)
            stated = re.search(r"\b(\d+) (?:diagnostic )?facts? left out\b", rendered)
            if not stated and named == 0:
                lost.append("%d build diagnostic(s) in the original are absent from the render and no omission is "
                            "stated" % len(missing))
            elif not stated and named < len(missing):
                lost.append("%d of %d build diagnostic(s) are neither shown nor counted in the render"
                            % (len(missing) - named, len(diagnostics)))

    if hunks:
        # A hunk header is a change site. Carrying every hunk, or stating an omission, passes; a silent drop does not.
        missing = [h for h in hunks if h not in rendered]
        if missing and not re.search(r"\b(\d+) (?:hunk|change|diff)s? left out\b", rendered):
            lost.append("%d diff hunk(s) in the original are absent from the render and no omission is stated"
                        % len(missing))

    if lost:
        return Coverage(False, "; ".join(lost), len(values), len(locations), lost)
    return Coverage(True, "every value, location and build diagnostic the original carried is still shown or counted",
                    len(values), len(locations))


def gate(original: str, rendered: str) -> Tuple[bool, str]:
    """The gate as the candidate builder uses it: (accept, reason)."""
    cov = extraction_coverage(original, rendered)
    return cov.ok, cov.reason
