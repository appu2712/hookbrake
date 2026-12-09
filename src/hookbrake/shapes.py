"""Content-type compaction for structured tool output: JSON, diffs and aligned tables.

A test log is not the only oversized output an agent sees. This module keeps the part an agent acts on
(changed lines, the interesting fields, the first rows) and replaces the bulk with one annotated elision
line, so the model knows what is missing and how much.

Nothing here decides on its own that a replacement is worth it: every shape is gated on a local token
estimate and returns None when the result is not smaller, and the compactor's own token gate runs again on
the whole output. Unparseable input returns None (fail closed, original text kept).
"""

from __future__ import annotations

import json
import re
from typing import Any, List, Optional, Tuple

from .tokens import estimate_tokens

_JSON_MAX_ITEMS = 40
_JSON_HEAD = 24
_JSON_TAIL = 4
_JSON_STR_MAX = 400
_JSON_DEPTH = 6

_DIFF_CONTEXT_EDGE = 2
_TABLE_MIN_ROWS = 30
_TABLE_HEAD = 12
_TABLE_TAIL = 6

# A row that mentions trouble is never dropped: if one hides in the middle of a table, that table is left alone.
_TROUBLE = re.compile(
    r"error|fail|warn|exception|traceback|panic|fatal|denied|refused|timeout|timed out|crash|backoff|"
    r"unhealthy|notready|pending|evicted|oom|degraded|restart",
    re.IGNORECASE,
)
# Log lines can look like a table (a timestamp, a level and a message line up). Those belong to the log path,
# which pins failures and hints at the raw log, so a block that is mostly log lines is never table-elided.
_LOGLINE = re.compile(
    r"^\s*(?:\[?\d{4}-\d{2}-\d{2}|\[?\d{2}:\d{2}:\d{2}|\[?\d{1,2}/\d{1,2}/\d{2,4}|\[?\d{4}/\d{2}/\d{2})"
)
_COLUMNS = re.compile(r"\S\s{2,}\S")


def _elision(n: int, what: str) -> str:
    return "... [hookbrake: {:,} {} elided] ...".format(n, what)


def _json_value(value: Any, depth: int = 0) -> Any:
    """Copy of a JSON value with the bulk replaced by annotated strings (the result stays valid JSON)."""
    if isinstance(value, str):
        if len(value) > _JSON_STR_MAX:
            keep = _JSON_STR_MAX // 2
            return (
                value[:keep]
                + f" ... [hookbrake: {len(value) - 2 * keep:,} chars elided] ... "
                + value[-keep:]
            )
        return value
    if depth >= _JSON_DEPTH:
        if isinstance(value, dict):
            return f"... [hookbrake: object with {len(value)} keys elided] ..."
        if isinstance(value, list):
            return f"... [hookbrake: list of {len(value)} items elided] ..."
        return value
    if isinstance(value, list):
        if len(value) > _JSON_MAX_ITEMS:
            head = [_json_value(v, depth + 1) for v in value[:_JSON_HEAD]]
            tail = [_json_value(v, depth + 1) for v in value[-_JSON_TAIL:]]
            middle = len(value) - _JSON_HEAD - _JSON_TAIL
            return head + [f"... [hookbrake: {middle:,} more items elided] ..."] + tail
        return [_json_value(v, depth + 1) for v in value]
    if isinstance(value, dict):
        return {k: _json_value(v, depth + 1) for k, v in value.items()}
    return value


def compact_json(text: str) -> Optional[str]:
    """Shrink a large JSON document, keeping every key and the first and last items of a long list."""
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        data = json.loads(stripped)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, (dict, list)):
        return None
    reduced = _json_value(data)
    if reduced == data:
        return None
    try:
        out = json.dumps(reduced, indent=2 if "\n" in stripped else None, ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    return out if estimate_tokens(out) < estimate_tokens(text) else None


def compact_diff(text: str) -> Optional[str]:
    """Keep every changed line and the edges of each context run; elide the unchanged middle of a run."""
    if "diff --git " not in text and text.count("\n@@ ") < 2:
        return None
    out: List[str] = []
    run: List[str] = []

    def flush_run() -> None:
        if not run:
            return
        if len(run) <= _DIFF_CONTEXT_EDGE * 2:
            out.extend(run)
        else:
            out.extend(run[:_DIFF_CONTEXT_EDGE])
            out.append(_elision(len(run) - 2 * _DIFF_CONTEXT_EDGE, "unchanged diff lines"))
            out.extend(run[-_DIFF_CONTEXT_EDGE:])
        run.clear()

    for line in text.splitlines():
        if line.startswith(("+", "-", "@@", "diff --git ", "index ", "--- ", "+++ ", "Binary files ")):
            flush_run()
            out.append(line)
            continue
        run.append(line)
    flush_run()
    result = "\n".join(out)
    if result == text:
        return None
    return result if estimate_tokens(result) < estimate_tokens(text) else None


def compact_table(text: str) -> Optional[str]:
    """Keep the header, the first rows and the last rows of a long aligned table; elide the middle rows.

    A block only counts as a table when its rows line up: at least two cells split on two-or-more spaces, and
    almost every row in the block has the same number of cells. That keeps ordinary log lines out.
    """
    lines = text.splitlines()
    out: List[str] = []
    i = 0
    changed = False
    while i < len(lines):
        if not _COLUMNS.search(lines[i]):
            out.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and _COLUMNS.search(lines[j]):
            j += 1
        block = lines[i:j]
        cells = [[c for c in re.split(r"\s{2,}", row.strip()) if c] for row in block]
        widths = [len(c) for c in cells]
        width = max(set(widths), key=widths.count)  # the usual column count; a header may differ by one
        aligned = sum(1 for w in widths if w == width)
        loglines = sum(1 for row in block if _LOGLINE.match(row))
        if (
            len(block) >= _TABLE_MIN_ROWS
            and width >= 2
            and aligned >= 0.9 * len(block)
            and loglines < 0.3 * len(block)
        ):
            middle = block[_TABLE_HEAD : len(block) - _TABLE_TAIL]
            if middle and not any(_TROUBLE.search(row) for row in middle):
                out.extend(block[:_TABLE_HEAD])
                out.append(_elision(len(middle), "table rows"))
                out.extend(block[len(block) - _TABLE_TAIL :])
                changed = True
                i = j
                continue
        out.extend(block)
        i = j
    if not changed:
        return None
    result = "\n".join(out)
    return result if estimate_tokens(result) < estimate_tokens(text) else None


_SHAPES: Tuple[Tuple[str, Any], ...] = (
    ("json", compact_json),
    ("diff", compact_diff),
    ("table", compact_table),
)


def compact_shape(text: str) -> Optional[Tuple[str, str]]:
    """First shape that parses this text and shrinks it on the token estimate: (new_text, strategy_name)."""
    for name, fn in _SHAPES:
        try:
            out = fn(text)
        except Exception:  # noqa: BLE001 - a shape bug must never cost the original output
            continue
        if out is not None and estimate_tokens(out) < estimate_tokens(text):
            return out, name
    return None
