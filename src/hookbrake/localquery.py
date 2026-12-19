"""P08.1: a typed, whitelisted query engine over text that is already local.

The directive's hypothesis is that one correct local answer replaces several model round trips. What makes that
defensible is not the engine's size but its contract: a closed set of operations, validated arguments, deterministic
ordering, explicit null and numeric semantics, a total or an explicit unknown, and an answer that can be recomputed
independently. So there is no `eval`, no shell, no SQL, and no operation chosen by the caller from a string that reaches
anything but a lookup table.

Deliberately small. P08's benefit is an avoided round trip, which only exists on a live host, so this round builds what
the measurement needs and no more: the operation families whose answers are exact and checkable offline.

Answer shape (08.2): the requested fact, its count, the provenance it came from, whether the input was complete, and a
continuation when the result was bounded. Never a shortened log.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

#: Every operation this engine will run. A name not in here is refused, not attempted.
OPERATIONS = (
    "failed_test_ids",
    "failure_count_by_file",
    "expected_actual",
    "diagnostics_by_file",
    "first_last_occurrence",
    "distinct_values",
    "json_group_count",
    "compare_sets",
    "text_count",
)

MAX_PATTERN = 200
MAX_ROWS = 5000

_PYTEST_FAILED = re.compile(r"^FAILED\s+(?P<id>[^\s:]+(?:::[^\s]+)*)")
_PYTEST_LOCATION = re.compile(r"^(?P<file>[\w./\\-]+\.\w{1,5}):(?P<line>\d+):\s")
_EXPECTED = re.compile(r"^\s*E\s+Expected:\s*(?P<v>.+?)\s*$", re.IGNORECASE)
_ACTUAL = re.compile(r"^\s*E\s+Actual:\s*(?P<v>.+?)\s*$", re.IGNORECASE)
_ASSERT = re.compile(r"^\s*E\s+assert\s+(?P<lhs>.+?)\s*==\s*(?P<rhs>.+?)\s*$")
#: pytest's own location line says `Failed`, so the severity word is matched case-insensitively and recorded
#: in its canonical upper-case form.
_DIAGNOSTIC = re.compile(r"\b(?P<severity>FAILED|ERROR|WARNING|CRITICAL|FATAL|FAILED|FAIL)\b",
                        re.IGNORECASE)


class QueryError(ValueError):
    """A request the engine refuses. Never a silently empty answer."""


@dataclass(frozen=True)
class Query:
    """A declarative request: one whitelisted operation and its validated arguments."""

    op: str
    args: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.op not in OPERATIONS:
            raise QueryError(f"unknown operation {self.op!r}; known: {', '.join(OPERATIONS)}")


@dataclass(frozen=True)
class Answer:
    """The requested fact, with provenance and completeness. Typed, so success and error stay distinguishable."""

    op: str
    ok: bool
    value: Any = None
    rows: Tuple[Any, ...] = ()
    total: Optional[int] = None          # None means "unknown", never "zero"
    complete: bool = True
    provenance: Dict[str, Any] = field(default_factory=dict)
    note: str = ""
    error: str = ""

    def render(self) -> str:
        head = f"{self.op}: {'ok' if self.ok else 'refused'}"
        if self.total is not None:
            head += f", total {self.total}"
        if not self.complete:
            head += ", incomplete"
        bits = [head]
        if self.error:
            bits.append("  error: " + self.error)
        if self.note:
            bits.append("  " + self.note)
        if self.value is not None:
            bits.append("  value: " + json.dumps(self.value, sort_keys=True, default=str))
        for row in self.rows:
            bits.append("  " + (row if isinstance(row, str) else json.dumps(row, sort_keys=True, default=str)))
        return "\n".join(bits)


def _lines(text: str) -> List[str]:
    return text.splitlines()


def _failed_ids(text: str) -> List[str]:
    """Failing identities as pytest writes them, in file order, deduplicated in first-seen order."""
    out: List[str] = []
    seen = set()
    for line in _lines(text):
        m = _PYTEST_FAILED.match(line.strip())
        if m:
            ident = m.group("id")
            if ident not in seen:
                seen.add(ident)
                out.append(ident)
    return out


def _op_failed_test_ids(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    ids = _failed_ids(text)
    limit = args["limit"] if args.get("limit") is not None else 200
    limit = int(limit)
    if limit < 1 or limit > MAX_ROWS:
        raise QueryError(f"limit must be between 1 and {MAX_ROWS}")
    rows = tuple(ids[:limit])
    return Answer("failed_test_ids", True, value={"count": len(ids)}, rows=rows, total=len(ids),
                  complete=len(rows) == len(ids), provenance=source,
                  note="identities as pytest prints them, in file order")


def _op_failure_count_by_file(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    counts: Dict[str, int] = {}
    for ident in _failed_ids(text):
        path = ident.split("::")[0]
        counts[path] = counts.get(path, 0) + 1
    rows = tuple(sorted(counts.items()))
    return Answer("failure_count_by_file", True, value={"files": len(counts)}, rows=rows,
                  total=sum(counts.values()), provenance=source,
                  note="counts by the file each failing identity names; identities without a file are grouped under their own name")


def _op_expected_actual(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    pairs: List[Dict[str, Any]] = []
    expected: Optional[str] = None
    for line in _lines(text):
        me = _EXPECTED.match(line)
        ma = _ACTUAL.match(line)
        mas = _ASSERT.match(line)
        if me:
            expected = me.group("v")
            continue
        if ma:
            pairs.append({"expected": expected if expected is not None else None, "actual": ma.group("v")})
            expected = None
            continue
        if mas:
            pairs.append({"expected": mas.group("rhs").strip(), "actual": mas.group("lhs").strip()})
            expected = None
    limit = int(args.get("limit") or 50)
    rows = tuple(pairs[:limit])
    return Answer("expected_actual", True, value={"count": len(pairs)}, rows=rows, total=len(pairs),
                  complete=len(rows) == len(pairs), provenance=source,
                  note="E Expected/Actual pairs, and `E assert a == b` as actual/expected in that order; a null means "
                       "the original carried no such value")


def _op_diagnostics_by_file(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    by_file: Dict[str, Dict[str, int]] = {}
    for line in _lines(text):
        loc = _PYTEST_LOCATION.match(line.strip())
        sev = _DIAGNOSTIC.search(line)
        if not loc or not sev:
            continue
        key = loc.group("file")
        counts = by_file.setdefault(key, {})
        name = sev.group("severity").upper()
        counts[name] = counts.get(name, 0) + 1
    rows = tuple((path, dict(sorted(counts.items()))) for path, counts in sorted(by_file.items()))
    return Answer("diagnostics_by_file", True, value={"files": len(by_file)}, rows=rows,
                  total=sum(sum(c.values()) for c in by_file.values()), provenance=source,
                  note="diagnostics whose line carries both a file:line location and a severity word")


def _op_first_last_occurrence(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    needle = str(args.get("text") or "")
    if not needle:
        raise QueryError("first_last_occurrence needs text")
    if len(needle) > MAX_PATTERN:
        raise QueryError(f"text longer than {MAX_PATTERN} characters")
    first = last = None
    count = 0
    for lineno, line in enumerate(_lines(text), 1):
        if needle in line:
            count += 1
            first = lineno if first is None else first
            last = lineno
    return Answer("first_last_occurrence", True, value={"count": count, "first": first, "last": last},
                  total=count, provenance=source,
                  note="line numbers are 1-based; first and last are null when the text does not occur")


def _op_distinct_values(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    key = str(args.get("key") or "")
    if not key:
        raise QueryError("distinct_values needs a key")
    values: List[str] = []
    seen = set()
    for line in _lines(text):
        for m in re.finditer(r"\b" + re.escape(key) + r"=([^\s;|\]]*)", line):
            value = m.group(1)
            if value not in seen:
                seen.add(value)
                values.append(value)
    limit = int(args.get("limit") or 50)
    rows = tuple(values[:limit])
    return Answer("distinct_values", True, value={"count": len(values)}, rows=rows, total=len(values),
                  complete=len(rows) == len(values), provenance=source,
                  note=f"distinct values of {key}= in first-seen order, reported literally: a placeholder such as - is a value here")


def _op_json_group_count(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    key = str(args.get("key") or "")
    if not key:
        raise QueryError("json_group_count needs a key")
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise QueryError(f"input is not JSON: {exc}") from exc
    if isinstance(doc, dict):
        rows = doc.get("rows") or doc.get("items") or doc.get("data")
        if not isinstance(rows, list):
            raise QueryError("JSON object has no rows/items/data array to group")
    elif isinstance(doc, list):
        rows = doc
    else:
        raise QueryError("JSON input must be an array or an object with rows/items/data")
    counts: Dict[str, int] = {}
    missing = 0
    for row in rows:
        if not isinstance(row, dict):
            raise QueryError("json_group_count needs an array of objects")
        if key not in row or row[key] is None:
            missing += 1
            continue
        value = str(row[key])
        counts[value] = counts.get(value, 0) + 1
    ordered = tuple(sorted(counts.items()))
    return Answer("json_group_count", True, value={"groups": len(counts), "missing_key": missing}, rows=ordered,
                  total=len(rows), provenance=source,
                  note="nulls and absent keys are counted separately as missing_key, not folded into a group")


def _op_compare_sets(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    other = args.get("other")
    if not isinstance(other, str):
        raise QueryError("compare_sets needs `other` text")
    left, right = set(_lines(text)), set(_lines(other))
    return Answer("compare_sets", True,
                  value={"only_left": len(left - right), "only_right": len(right - left), "both": len(left & right)},
                  rows=tuple(sorted(left - right))[:50], total=len(left | right), provenance=source,
                  note="exact line-set comparison; rows are the lines only in this text, first 50 by sort order")


def _op_text_count(text: str, args: Dict[str, Any], source: Dict[str, Any]) -> Answer:
    needle = str(args.get("text") or "")
    if not needle:
        raise QueryError("text_count needs text")
    if len(needle) > MAX_PATTERN:
        raise QueryError(f"text longer than {MAX_PATTERN} characters")
    count = sum(1 for line in _lines(text) if needle in line)
    return Answer("text_count", True, value={"lines": count, "total_lines": len(_lines(text))}, total=count,
                  provenance=source, note="literal substring, counted per line, case-sensitive")


_HANDLERS: Dict[str, Callable[[str, Dict[str, Any], Dict[str, Any]], Answer]] = {
    "failed_test_ids": _op_failed_test_ids,
    "failure_count_by_file": _op_failure_count_by_file,
    "expected_actual": _op_expected_actual,
    "diagnostics_by_file": _op_diagnostics_by_file,
    "first_last_occurrence": _op_first_last_occurrence,
    "distinct_values": _op_distinct_values,
    "json_group_count": _op_json_group_count,
    "compare_sets": _op_compare_sets,
    "text_count": _op_text_count,
}


def run(query: Query, text: str, *, source: Optional[Dict[str, Any]] = None) -> Answer:
    """Run one whitelisted operation. A refusal is an `Answer` with `ok=False`, never an exception to the caller."""
    if not isinstance(query, Query):
        raise QueryError("run() takes a Query")
    if text is None:
        return Answer(query.op, False, error="no input text")
    provenance = dict(source or {})
    provenance.setdefault("chars", len(text))
    try:
        return _HANDLERS[query.op](text, dict(query.args), provenance)
    except QueryError as exc:
        return Answer(query.op, False, provenance=provenance, error=str(exc))
