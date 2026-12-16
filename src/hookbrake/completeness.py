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

SHAPES: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    (CLASS_COMPILER_LOCATION, re.compile(r"^\s*[\w./\\-]+\.\w{1,6}:\d+(?::\d+)?:\s*\S")),
    (CLASS_TSC_PAREN, re.compile(r"^\s*[\w./\\-]+\.\w{1,6}\(\d+,\d+\):\s*(?:error|warning)\s+TS\d+")),
    (CLASS_TEST_FAILURE, re.compile(r"^(?:FAILED\s+\S|FAIL\s+\S|--- FAIL:|\s*●\s|\s*✕\s|\s*×\s)")),
    (CLASS_ERROR_CODE, re.compile(r"^\s*(?:error\[E\d+\]|error:|fatal error:|ERROR:)\s*\S")),
    (CLASS_TRACEBACK, re.compile(r"^\s*Traceback \(most recent call last\):")),
    (CLASS_MERGE_CONFLICT, re.compile(r"^(?:CONFLICT\s|<<<<<<<\s|>>>>>>>\s|fatal:\s)")),
)

#: What each parser claims it can extract. This is a statement about the parser, not about the gate: the audit compares
#: the two, and a class a parser claims that the gate cannot see is reported as unverifiable.
CONTRACTS: Dict[str, Tuple[str, ...]] = {
    "pytest": (CLASS_TEST_FAILURE, CLASS_COMPILER_LOCATION),
    "jest": (CLASS_TEST_FAILURE, CLASS_ERROR_CODE),
    "python-traceback": (CLASS_TRACEBACK, CLASS_COMPILER_LOCATION),
    "go": (CLASS_TEST_FAILURE, CLASS_COMPILER_LOCATION),
    "rustc": (CLASS_ERROR_CODE, CLASS_COMPILER_LOCATION),
    "typescript": (CLASS_TSC_PAREN, CLASS_COMPILER_LOCATION),
    "gcc": (CLASS_COMPILER_LOCATION,),
    "clang": (CLASS_COMPILER_LOCATION,),
    "git": (CLASS_MERGE_CONFLICT,),
    "generic": (CLASS_COMPILER_LOCATION,),
    "hbdiag": (),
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


def _accounted_line(line: str, payload: str) -> bool:
    """A diagnostic line is accounted for when the payload carries it, or carries its location."""
    if line in payload:
        return True
    m = re.match(r"^\s*([\w./\\-]+\.\w{1,6}):(\d+)", line)
    if m and f"{m.group(1)}:{m.group(2)}" in payload:
        return True
    m = re.match(r"^\s*([\w./\\-]+\.\w{1,6})\((\d+),", line)
    if m and f"{m.group(1)}:{m.group(2)}" in payload:
        return True
    # A test-failure marker is accounted for when its identity appears anywhere in the payload.
    m = re.match(r"^(?:FAILED\s+|--- FAIL:\s*|FAIL\s+)(\S+)", line)
    if m and m.group(1) in payload:
        return True
    return False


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
    missing: List[str] = []
    accounted = 0
    for name, lines in inv.lines.items():
        for line in lines:
            if _accounted_line(line, payload):
                accounted += 1
            else:
                missing.append(line)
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
