"""Independent extraction-completeness gate: does the payload still contain every diagnostic the raw text carries?

Why this exists, in the supervisor's words: cohorts 4 and 5 showed a systemic weakness, and the fix cannot be another
parser correction. The fact check compares what the parser extracted with what the payload carries, so when a parser
never sees a line there is nothing to compare and the payload passes. A gate that reads the raw text with its own,
grammar-agnostic shapes does not share that blind spot.

The posture is the important part. Three outcomes, and only one of them permits an optimization:

* **complete** - every diagnostic-shaped line in the raw text is either carried in the payload or covered by a stated
  omission count. An optimization may be emitted.
* **incomplete** - the raw text carries diagnostics the payload does not account for. Refused; the native output stands.
* **unknown** - the gate cannot establish what the payload contains, because it recognises no diagnostic shapes in text
  that is clearly not trivially short, or because a shape is ambiguous. Refused; the native output stands.

That third outcome is the default posture the supervisor asked for: when completeness cannot be established, the
answer is pass-through, not a guess. A tool that optimizes only what it can prove is a tool whose savings are real.

This module deliberately does not parse tools. It reads shapes: `path:line[:col]: message`, `path(line,col): error
CODE:`, severity-prefixed compiler lines, test-failure markers, rustc error codes, traceback headers, jest bullets. Each
shape is counted from the raw text, never from the parser's events.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

COMPLETE = "complete"
INCOMPLETE = "incomplete"
UNKNOWN = "unknown"

#: Text shorter than this with no recognised shape is treated as "nothing at stake" rather than "unknown": a two-line
#: output cannot hide a diagnostic class the gate knows nothing about.
TRIVIAL_CHARS = 200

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

#: What each parser claims it can extract. This is a statement about the parser, not about the gate: the audit compares
#: the two, and a class a parser claims that the gate cannot see is reported as unverifiable.
CONTRACTS: Dict[str, Tuple[str, ...]] = {
    # Keyed by the registry's own parser name, not by a hand-written label: the audit asserts set equality between
    # this table and `parsers.PARSERS`, so a parser cannot exist without a contract or a contract without a parser.
    "hookbrake": (),
    "pytest": (CLASS_TEST_FAILURE, CLASS_COMPILER_LOCATION),
    "jest": (CLASS_TEST_FAILURE, CLASS_ERROR_CODE),
    "python": (CLASS_TRACEBACK, CLASS_COMPILER_LOCATION),
    "go-test": (CLASS_TEST_FAILURE, CLASS_COMPILER_LOCATION),
    "rustc": (CLASS_ERROR_CODE, CLASS_ARROW_SPAN, CLASS_COMPILER_LOCATION),
    "tsc": (CLASS_TSC_PAREN, CLASS_COMPILER_LOCATION),
    "git": (CLASS_MERGE_CONFLICT,),
    "clang": (CLASS_COMPILER_LOCATION,),
    "gcc": (CLASS_COMPILER_LOCATION,),
    "generic": (CLASS_COMPILER_LOCATION,),
}


@dataclass
class Inventory:
    """What the raw text carries, counted by shape rather than by any parser's reading of it."""

    by_class: Dict[str, int] = field(default_factory=dict)
    lines: Dict[str, Tuple[str, ...]] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.by_class.values())

    def classes(self) -> Tuple[str, ...]:
        return tuple(sorted(c for c, n in self.by_class.items() if n))


@dataclass
class Verdict:
    status: str
    expected: int = 0
    accounted: int = 0
    missing: Tuple[str, ...] = ()
    classes: Tuple[str, ...] = ()
    reason: str = ""

    @property
    def allows_optimization(self) -> bool:
        return self.status == COMPLETE

    def render(self) -> str:
        return (f"completeness {self.status}: {self.accounted}/{self.expected} accounted"
                + (f", missing {len(self.missing)}" if self.missing else "")
                + (f" ({self.reason})" if self.reason else ""))


def inventory(text: str) -> Inventory:
    """Count the diagnostic-shaped lines in `text`, independently of any parser."""
    found: Dict[str, List[str]] = {}
    for line in (text or "").splitlines():
        for name, rx in SHAPES:
            if rx.match(line):
                found.setdefault(name, []).append(line.strip())
                break          # one line is one diagnostic, whichever shape claims it first
    return Inventory(by_class={k: len(v) for k, v in found.items()},
                     lines={k: tuple(v) for k, v in found.items()})


LOCATION_RE = re.compile(r"([\w./\\-]+\.\w{1,6}):(\d+)")
PAREN_LOCATION_RE = re.compile(r"([\w./\\-]+\.\w{1,6})\((\d+),")
FAILURE_ID_RE = re.compile(r"^(?:FAILED\s+|--- FAIL:\s*|FAIL\s+)(\S+)")


def _location_key(line: str) -> Optional[str]:
    """The location a diagnostic line points at, in the `path:line` form a payload would carry."""
    m = LOCATION_RE.search(line) or PAREN_LOCATION_RE.search(line)
    if m:
        return f"{m.group(1)}:{m.group(2)}"
    m = re.search(r"\((?:[\w.$]+\.\w{1,6}):(\d+)\)", line)      # JVM frame
    if m:
        return m.group(0)[1:-1]
    return None


#: A leading severity word, which a render may drop while keeping the message itself.
SEVERITY_PREFIX_RE = re.compile(r"^\s*(?:error\[[A-Z]\d+\]|error|warning|fatal error|ERROR|WARN)\s*:?\s*")

#: The exception line that terminates a traceback: `ValueError: no rows`, `RuntimeError: ...`.
EXCEPTION_RE = re.compile(r"^\s*([A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit))\b:?")


def traceback_identities(text: str) -> Dict[str, List[str]]:
    """For each traceback header, the exception identity it introduces.

    A `Traceback (most recent call last):` header is a marker, not a diagnostic, and demanding that a render echo the
    boilerplate would be a rule about wording rather than about loss. What a render must not lose is the exception the
    traceback ended in, so a header is accounted for when the payload carries that exception's identity. This is how a
    Python traceback render can be complete without carrying eleven lines of stack boilerplate.
    """
    out: Dict[str, List[str]] = {}
    pending: List[str] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("Traceback (most recent call last)"):
            pending.append(stripped)
            continue
        if pending:
            m = EXCEPTION_RE.match(stripped)
            if m:
                for header in pending:
                    out.setdefault(header, []).append(m.group(1))
                pending = []
    return out


def _unaccounted(lines: Sequence[str], payload: str,
                 traceback_map: Optional[Dict[str, List[str]]] = None) -> List[str]:
    """Which of these diagnostic lines the payload does not account for.

    Three passes, each narrower than the last, and none of them trusts a parser:

    1. verbatim - the line appears in the payload, counted, so a payload carrying two of three identical lines is
       short by one rather than accounted for;
    2. location - the payload carries the line's location. Guarded by multiplicity: a location the original points at
       twice is only accounted for twice if the payload carries that location twice, because two diagnostics at one
       location is the ordinary shape of a multi-error compile and dropping one is exactly the cohort 5 failure;
    3. identity - a test-failure marker whose identity appears in the payload.
    """
    remaining = list(lines)
    left: List[str] = []

    # 1. verbatim, with multiplicity.
    verbatim_budget = {line: payload.count(line) for line in set(remaining)}
    for line in remaining:
        if verbatim_budget.get(line, 0) > 0:
            verbatim_budget[line] -= 1
        else:
            left.append(line)
    remaining, left = left, []

    # 2. location, with a multiplicity guard that excludes locations the verbatim pass already spent.
    key_lines: Dict[str, List[str]] = {}
    for line in remaining:
        key = _location_key(line)
        if key:
            key_lines.setdefault(key, []).append(line)
        else:
            left.append(line)
    for key, group in key_lines.items():
        spent = sum(1 for line in lines if key in line and payload.count(line) > 0)
        budget = payload.count(key) - spent
        if budget >= len(group):
            continue
        left.extend(group[max(budget, 0):] if budget > 0 else group)

    # 2b. a traceback header is accounted for by the exception it introduces, with the same multiplicity discipline.
    if traceback_map:
        remaining = []
        for line in left:
            ids = traceback_map.get(line)
            if ids and ids:
                ident = ids.pop(0)
                if ident in payload:
                    continue
            remaining.append(line)
        left = remaining

    # 2c. a severity-prefixed line with no location is accounted for by its message text, which is what a render can
    # carry: `error: aborting due to 1 previous error` has no file to point at, so its message is its identity.
    remaining = []
    body_budget: Dict[str, int] = {}
    for line in left:
        if line in payload:
            # Its exact text is present but the verbatim budget was already spent: this is a duplicate the payload
            # carries once, and matching its message again would launder the missing copy.
            remaining.append(line)
            continue
        body = SEVERITY_PREFIX_RE.sub("", line).strip()
        if len(body) < 8:
            remaining.append(line)
            continue
        if body not in body_budget:
            body_budget[body] = payload.count(body)
        if body_budget[body] > 0:
            body_budget[body] -= 1
            continue
        remaining.append(line)
    left = remaining

    # 3. identity, with the same multiplicity guard: a test named twice in the original is not accounted for by the
    # payload naming it once.
    verbatim_identities: Dict[str, int] = {}
    for line in lines:
        m = FAILURE_ID_RE.match(line)
        if m and payload.count(line) > 0:
            verbatim_identities[m.group(1)] = verbatim_identities.get(m.group(1), 0) + 1
    still: List[str] = []
    for line in left:
        m = FAILURE_ID_RE.match(line)
        if m:
            ident = m.group(1)
            budget = payload.count(ident) - verbatim_identities.get(ident, 0)
            if budget > 0:
                verbatim_identities[ident] = verbatim_identities.get(ident, 0) + 1
                continue
        still.append(line)
    return still


def _stated_omission(payload: str) -> Optional[int]:
    m = re.search(r"\b(\d+) (?:diagnostic )?facts? left out\b", payload or "")
    return int(m.group(1)) if m else None


def assess(text: str, payload: str, *, parser: str = "") -> Verdict:
    """Is every diagnostic the raw text carries accounted for in `payload`?

    `parser` is informational: it lets the reason name the parser whose contract is in question, and it lets the audit
    compare a claim against what the gate can actually see. The verdict itself never trusts it.
    """
    inv = inventory(text)
    if inv.total == 0:
        if len(text or "") < TRIVIAL_CHARS:
            return Verdict(COMPLETE, 0, 0, (), (), "no diagnostic shapes and nothing long enough to hide one")
        return Verdict(UNKNOWN, 0, 0, (), (), "no recognised diagnostic shapes in a non-trivial payload, so "
                                              "completeness cannot be established; the native output stands")
    all_lines: List[str] = [line for lines in inv.lines.values() for line in lines]
    missing = _unaccounted(all_lines, payload, traceback_identities(text or ""))
    accounted = len(all_lines) - len(missing)
    stated = _stated_omission(payload)
    if stated is not None and len(missing) <= stated:
        # The payload states how many it left out and the number covers what is actually missing.
        return Verdict(COMPLETE, inv.total, inv.total, (), inv.classes(),
                       f"payload states {stated} omitted fact(s), covering {len(missing)} not shown")
    if missing:
        # Ambiguity resolves to decline: a line that looks like a diagnostic and is not accounted for means the payload
        # cannot be shown complete, whatever the parser thought.
        return Verdict(INCOMPLETE, inv.total, accounted, tuple(missing[:5]), inv.classes(),
                       f"{len(missing)} diagnostic line(s) in the original are not in the payload and no count covers "
                       f"them" + (f"; parser {parser} claimed this text" if parser else ""))
    return Verdict(COMPLETE, inv.total, accounted, (), inv.classes(),
                   "every diagnostic-shaped line is carried or counted")


def audit(texts: Dict[str, str]) -> List[Dict[str, object]]:
    """For each parser, what it claims against what the gate can see in the given texts.

    This is the audit the directive asks for, expressed as data rather than prose: a class a parser claims that the gate
    cannot recognise is `unverifiable`, and a text that carries a class no parser claims is `unclaimed`.
    """
    rows: List[Dict[str, object]] = []
    for name, classes in CONTRACTS.items():
        seen = set()
        for text in texts.values():
            seen.update(inventory(text).classes())
        rows.append({
            "parser": name,
            "claims": classes,
            "gate_can_see": tuple(sorted(seen)),
            "unverifiable_claims": tuple(sorted(set(classes) - {c for c, _ in SHAPES})),
            "unclaimed_classes": tuple(sorted(seen - set(classes))),
        })
    return rows
