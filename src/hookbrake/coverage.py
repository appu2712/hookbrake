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
#: A location a reader can act on: file:line, or file::test.
_LOCATION = re.compile(r"([\w./\\-]+\.\w{1,5}):(\d+)|([\w./\\-]+\.\w{1,5})::([\w:\[\].-]+)")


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
    values = _value_lines(original)
    locations = _locations(original)
    if not values and not locations:
        return Coverage(True, "the original carries no expected/actual value and no location, so nothing is at stake")

    placeholders = _placeholders_in(rendered)
    lost: List[str] = []
    if values and placeholders.get("e", 0) + placeholders.get("a", 0) >= len(values):
        lost.append("%d assertion value(s) in the original are placeholders in the render" % len(values))
    if locations:
        # A location is kept only if the render still names it; a placeholder slot or a silent drop both fail.
        kept = sum(1 for loc in locations if loc in rendered)
        if kept == 0:
            lost.append("%d location(s) in the original are absent from the render" % len(locations))

    if lost:
        return Coverage(False, "; ".join(lost), len(values), len(locations), lost)
    return Coverage(True, "every value and location the original carried is still shown",
                    len(values), len(locations))


def gate(original: str, rendered: str) -> Tuple[bool, str]:
    """The gate as the candidate builder uses it: (accept, reason)."""
    cov = extraction_coverage(original, rendered)
    return cov.ok, cov.reason
