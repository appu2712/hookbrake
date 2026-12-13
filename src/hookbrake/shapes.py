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

_DIFF_CONTEXT_EDGE = 2


def _elision(n: int, what: str) -> str:
    return "... [hookbrake: {:,} {} elided] ...".format(n, what)


def _no_duplicate_keys(pairs):
    """object_pairs_hook that refuses duplicate keys instead of silently keeping the last one."""
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError(f"duplicate key {k!r}")
        seen.add(k)
    return dict(pairs)


def _no_nonfinite(name):
    raise ValueError(f"non-finite number {name}")


def compact_json(text: str) -> Optional[str]:
    """Shrink a large JSON document by removing insignificant whitespace, and nothing else.

    Every key, item and value survives and the result parses to the same object, because the middle of a list
    is exactly where the decisive record hides (audit finding C12). A document with duplicate keys or with
    NaN/Infinity is left alone rather than silently rewritten (C13, C14). Number lexemes are re-serialised, so
    1.50 becomes 1.5; the value is unchanged.
    """
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        data = json.loads(stripped, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_nonfinite)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, (dict, list)):
        return None
    try:
        out = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return None
    if out == stripped:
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
    """Aligned tables are data, so no row is ever dropped.

    Middle-row elision cannot tell a decisive record from filler, and the trouble-word guard only catches rows
    that happen to use a known word (audit finding C15). Table compaction is declined: the text is returned
    untouched so the model sees every row.
    """
    return None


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
