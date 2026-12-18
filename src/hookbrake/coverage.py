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

#: The diagnostic classes the gate can recognise by shape alone. A parser that claims a class not listed here is
#: claiming something the gate cannot check, which the audit reports rather than hides.
CLASS_COMPILER_LOCATION = "compiler-location"      # path:line[:col]: message
CLASS_TSC_PAREN = "tsc-parenthesised"              # path(line,col): error TS1234: message
CLASS_TEST_FAILURE = "test-failure"                # FAILED id / --- FAIL: name / FAIL pkg / bullet
CLASS_ERROR_CODE = "error-code"                    # error[E0123]: ... / error: ...
CLASS_TRACEBACK = "traceback"                      # Traceback (most recent call last):
CLASS_MERGE_CONFLICT = "merge-conflict"            # CONFLICT (...) / <<<<<<< / fatal: ... 

CLASS_BRACKETED = "bracketed-prefix"      # [error] path:line: msg  (sbt/scala, gradle)
CLASS_MSBUILD = "msbuild-code"             # path(line,col): error CS1234: msg
CLASS_JVM_FRAME = "jvm-stack-frame"        # at pkg.Cls.method(File.java:12)
CLASS_KOTLIN = "kotlin-location"           # e: file:///x.kt:12:5 unresolved reference
CLASS_RUBY_LOC = "ruby-location"           # x.rb:12:in `method': msg
CLASS_ARROW_SPAN = "arrow-span"            # "  --> src/main.rs:4:9" (rustc full format)
CLASS_MAKE = "make-error"                  # make: *** [Makefile:12: target] Error 1

SHAPES: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    (CLASS_COMPILER_LOCATION, re.compile(r"^\s*[\w./\\-]+\.\w{1,6}:\d+(?::\d+)?:\s*\S")),
    (CLASS_TSC_PAREN, re.compile(r"^\s*[\w./\\-]+\.\w{1,6}\(\d+,\d+\):\s*(?:error|warning)\s+TS\d+")),
    (CLASS_TEST_FAILURE, re.compile(r"^(?:FAILED\s+\S|FAIL\s+\S|--- FAIL:|\s*●\s|\s*✕\s|\s*×\s)")),
    (CLASS_ERROR_CODE, re.compile(r"^\s*(?:error\[E\d+\]|error:|fatal error:|ERROR:)\s*\S")),
    (CLASS_TRACEBACK, re.compile(r"^\s*Traceback \(most recent call last\):")),
    (CLASS_MERGE_CONFLICT, re.compile(r"^(?:CONFLICT\s|<<<<<<<\s|>>>>>>>\s|fatal:\s)")),
    (CLASS_BRACKETED, re.compile(r"^\s*\[(?:error|ERROR|Error|warn|warning)\]\s+\S")),
    (CLASS_MSBUILD, re.compile(r"^\s*[\w./\\-]+\.\w{1,6}\(\d+(?:,\d+)?\):\s*(?:error|warning)\s+[A-Z]{1,4}\d+")),
    (CLASS_JVM_FRAME, re.compile(r"^\s*at\s+[\w.$]+\([\w.$]+\.\w{1,6}:\d+\)")),
    (CLASS_KOTLIN, re.compile(r"^\s*e:\s+(?:file://)?\S+\.\w{1,6}:\d+:\d+")),
    (CLASS_RUBY_LOC, re.compile(r"^\s*[\w./\\-]+\.rb:\d+:in\s")),
    (CLASS_ARROW_SPAN, re.compile(r"^\s*-->\s*\S+\.\w{1,6}:\d+:\d+")),
    (CLASS_MAKE, re.compile(r"^\s*make(?:\[\d+\])?: \*\*\*")),
)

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


#: A line that announces a passing or skipped test. Its `path::id` is a name in a progress list, not a place where
#: something went wrong, so it is not a fact the render has to keep. Without this, the per-item rule counted 59 passing
#: test ids in a one-failure log as locations and refused every sane render - the calibration test caught it.
_PASSING_LINE = re.compile(r"\b(?:PASSED|SKIPPED|XPASS|XFAIL|PASS|OK)\b|\bxfail\b", re.I)


def _locations(text: str) -> List[str]:
    out: List[str] = []
    for line in text.splitlines():
        if _PASSING_LINE.search(line):
            continue
        for m in _LOCATION.finditer(line):
            out.append(m.group(0))
    return out


def _distinct(items: List[str]) -> List[str]:
    """The same place named three times is one place: a loss count that triple-counts overstates what went missing."""
    seen: set = set()
    out: List[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _place_carried(place: str, rendered: str) -> bool:
    """Is this place still named in the render?

    A place is a path and a line number, and there are two ways to write one: `path:12`, which is how a compiler names
    it, and `File "path", line 12`, which is how a Python traceback names it. The first version of this rule compared
    the spelled form, so a traceback frame could never match even its own original - a check measuring the wrong
    artefact. The place is the path and the line; the spelling is not the place.
    """
    if place in rendered:
        return True
    m = re.match(r"^(?P<path>.+?):(?P<line>\d+)$", place)
    if not m:
        return False
    path, line = m.group("path"), m.group("line")
    return any(path in ln and re.search(r"(?<![\d])%s(?![\d])" % re.escape(line), ln)
               for ln in rendered.splitlines())


#: A route back to the stored original: the handle itself, or the command that prints it. An index that says
#: "retrieve by identity for detail" without naming one is describing a mechanism, not giving a way back.
_ROUTE = re.compile(r"\bhb-[0-9a-f]{8,64}\b|\bhookbrake artifact [0-9a-f]{8,64}\b", re.I)


def _names_a_route(rendered: str) -> bool:
    """Does the render name a route back, and declare itself an index? Both halves, or it is not disclosed."""
    return bool(_ROUTE.search(rendered) and re.search(r"index of \d+ events?", rendered, re.I))


def _omission_disclosed(rendered: str) -> bool:
    """Does the render say how many facts it left out, or declare itself an index with a way back?

    One definition, used by every per-item rule. Two private spellings of "it told you what it dropped" is how two
    rules end up disagreeing about the same render.
    """
    return bool(re.search(r"\b\d+ (?:facts?|values?|events?|locations?|lines?|diagnostics?|hunks?|changes?)\b"
                          r"[^.\n]{0,40}\bleft out\b", rendered, re.I)
                or _names_a_route(rendered))


#: A make target location: `make: *** [Makefile:12: test] Error 1`. The target has no file extension, so the generic
#: location pattern never sees it.
_MAKE_TARGET = re.compile(r"\[([\w./\\-]+:\d+):")

#: Shapes that name a place. A line of one of these classes carries a location, and that location is defended per
#: item like any other. Before this, seven of the thirteen classes were visible only to completeness, so a payload
#: that dropped a jvm frame or a make target was lossy by one list and clean by the other.
_SHAPE_LOCATION_CLASSES = frozenset({
    CLASS_COMPILER_LOCATION, CLASS_TSC_PAREN, CLASS_MSBUILD, CLASS_BRACKETED, CLASS_JVM_FRAME, CLASS_KOTLIN,
    CLASS_RUBY_LOC, CLASS_ARROW_SPAN, CLASS_MAKE,
})


def _shape_locations(text: str) -> List[str]:
    """Locations carried by the shapes the shared list recognises, whichever class claims the line first."""
    out: List[str] = []
    for line in text.splitlines():
        for name, rx in SHAPES:
            if not rx.match(line):
                continue
            if name in _SHAPE_LOCATION_CLASSES:
                m = (_MAKE_TARGET.search(line) if name == CLASS_MAKE else None) or \
                    _LOCATION.search(line) or _PAREN_LOCATION.search(line)
                if m:
                    out.append(m.group(0))
            break          # one line is one diagnostic, whichever shape claims it first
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
    locations = _distinct(_locations(original) + _traceback_frames(original) + _panic_sites(original)
                          + _failed_identities(original) + _shape_locations(original))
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
        # Per location, not in bulk. A render that keeps five of seven still lost two, and the two it lost are the ones
        # a reader needed; counting only "none survived" is how a payload passes while carrying a hole.
        missing = [loc for loc in locations if not _place_carried(loc, rendered)]
        if missing and not _omission_disclosed(rendered):
            lost.append("%d of %d location(s) in the original are absent from the render and no omission is stated"
                        % (len(missing), len(locations)))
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
