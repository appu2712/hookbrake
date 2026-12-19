"""Content-type candidate generation for structured tool output: JSON, diffs and aligned tables.

A test log is not the only oversized output an agent sees. This module keeps the part an agent acts on
(changed lines, the interesting fields, the first rows) and replaces the bulk with one annotated elision
line, so the model knows what is missing and how much.

This module only *generates* candidates. Whether a candidate is admissible is decided in `candidate.py`, on
the complete rendered payload, by the centralised controller; a shape that returned None because its own
heuristic said "not smaller" would be making an admission decision here, which the fourth directive (section 1)
separates out. Unparseable input returns None (fail closed, original text kept).
"""

from __future__ import annotations

import json
import math

import re
from typing import Any, List, Optional, Tuple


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
    # Candidate generation only: any document that came out lexically identical but shorter is a candidate. The
    # profitability decision belongs to the controller (`candidate.admission_basis`), which sees the complete
    # payload and records the basis it used.
    return out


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
    if result == text or len(result) >= len(text):
        return None
    return result


def compact_table(text: str) -> Optional[str]:
    """Aligned tables are data, so no row is ever dropped.

    Middle-row elision cannot tell a decisive record from filler, and the trouble-word guard only catches rows
    that happen to use a known word (audit finding C15). Table compaction is declined: the text is returned
    untouched so the model sees every row.
    """
    return None


# What each shape keeps. A lexical rewrite proves its own preservation (identical lexemes); a diff keeps every
# changed line but elides context, so it is only recoverable through the artifact the compactor writes.
SHAPE_PRESERVATION = {"json": "lexical-lossless", "diff": "lossy", "table": "lossy",
                      "diagnostics": "diagnostic-facts"}

def compact_diagnostics(text: str) -> Optional[str]:
    """Extract diagnostic events and render the most compact complete view (fourth directive, section 6).

    Generation only, like every other shape: the controller decides whether the result pays. An unknown format returns
    None so the native output survives untouched.
    """
    from .diagnostics import candidates, facts_preserved

    # Only fact-complete candidates may replace the output. The index view is deliberately not one of them: it points
    # at detail it does not carry, which is only safe once the artifact retrieval of section 8 exists alongside it.
    complete = [(name, rendered) for name, rendered in candidates(text)
                if name not in ("native", "diagnostics-indexed") and facts_preserved(text, rendered)[0]]
    if not complete:
        return None
    best = min(complete, key=lambda c: len(c[1]))[1]
    return best if len(best) < len(text) else None


_SHAPES: Tuple[Tuple[str, Any], ...] = (
    ("json", compact_json),
    ("diff", compact_diff),
    ("diagnostics", compact_diagnostics),
    ("table", compact_table),
)


def compact_shape(text: str) -> Optional[Tuple[str, str]]:
    """First shape that parses this text and produces a shorter document: (candidate_text, strategy_name).

    Generation only. The caller may pass the candidate on to the controller, which decides whether emitting it
    pays; a shape no longer vetoes its own candidate on a heuristic token count.
    """
    for name, fn in _SHAPES:
        try:
            out = fn(text)
        except Exception:  # noqa: BLE001 - a shape bug must never cost the original output
            continue
        if out is not None and len(out) < len(text):
            return out, name
    return None


def shape_preservation(name: str) -> str:
    """How much of the original a shape's candidate provably keeps."""
    return SHAPE_PRESERVATION.get(name, "lossy")
