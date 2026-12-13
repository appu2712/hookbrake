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
import math

from .tokens import _TOKENISH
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


# A whitespace-only rewrite has to save a real amount before it is worth a different document: below this the
# change is noise, and the caller is better off with the original bytes.
_JSON_MIN_SAVED_CHARS = 32


def _finite_lexeme(value: str) -> str:
    """Keep the numeric lexeme exactly as written; use float only to reject out-of-range magnitudes.

    `1e400` is valid JSON. Refusing it is HookBrake's policy, not the standard's, and the policy is kept so
    behaviour does not change silently; the point here is that the check never rewrites the number it checks.
    """
    try:
        finite = math.isfinite(float(value))
    except (OverflowError, ValueError):
        raise ValueError("number outside supported finite range")
    if not finite:
        raise ValueError("number outside supported finite range")
    return value


def compact_json(text: str) -> Optional[str]:
    """Shrink a large JSON document by removing insignificant whitespace, and nothing else.

    Every key, item and value survives (audit finding C12), and so does every lexical detail: `1.5000` stays
    `1.5000`, `1e-7` stays `1e-7`, `-0` stays `-0`, `"\u0041"` stays `"\u0041"`. The previous implementation
    parsed and re-serialised, which rewrote all four of those and changed the exact evidence an agent may be
    debugging. Parsing is now used only to validate; the output is built from the original characters, with
    whitespace outside strings dropped and everything inside a string left untouched.

    Duplicate keys and NaN/Infinity are still refused rather than rewritten (C13, C14).
    """
    stripped = text.strip(" \t\r\n")
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        parsed = json.loads(
            stripped,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_no_nonfinite,
            parse_float=_finite_lexeme,
            parse_int=str,
        )
    except (ValueError, RecursionError):
        return None
    if not isinstance(parsed, (dict, list)):
        return None

    out_parts: List[str] = []
    in_string = False
    escaped = False
    for ch in stripped:
        if in_string:
            out_parts.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out_parts.append(ch)
        elif ch not in " \t\r\n":
            out_parts.append(ch)
    out = "".join(out_parts)
    if out == text:
        return None
    if estimate_tokens(out) < estimate_tokens(text):
        return out
    # Whitespace-only rewrites need a second test. The heuristic estimate is max(chars/4, token runs), and JSON is
    # punctuation-dense, so the run count can dominate and make a smaller document look the same size: the runs are
    # identical by construction when only whitespace was removed. In that case the only thing that changed is the
    # whitespace, and the character bound is the honest comparison. Anything that is not whitespace-identical still
    # has to clear the full estimate.
    if (_TOKENISH.findall(out) == _TOKENISH.findall(stripped)
            and (len(stripped) - len(out)) >= _JSON_MIN_SAVED_CHARS):
        return out
    return None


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
