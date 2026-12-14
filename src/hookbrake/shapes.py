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


def compact_json(text: str, command: str = "", exit_code: Optional[int] = None) -> Optional[str]:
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


def compact_diff(text: str, command: str = "", exit_code: Optional[int] = None) -> Optional[str]:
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


def compact_table(text: str, command: str = "", exit_code: Optional[int] = None) -> Optional[str]:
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


# --- environment dumps and directory walks ---------------------------------------------------------

# A line of `env` / `printenv` output: NAME=value.
_ENV_LINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

# The names an agent is actually looking for when it dumps the environment, whatever the command said.
_ENV_KEEP = re.compile(
    r"^(?:PATH|HOME|PWD|SHELL|USER|LOGNAME|TERM|LANG|LANGUAGE|TZ|CI|VIRTUAL_ENV|CONDA_PREFIX|"
    r"PYTHONPATH|PYTHONHOME|NODE_PATH|GOPATH|JAVA_HOME|CARGO_HOME|RUSTUP_HOME|"
    r"http_proxy|https_proxy|no_proxy|all_proxy|HTTP_PROXY|HTTPS_PROXY|NO_PROXY|ALL_PROXY|"
    r"HOOKBRAKE_[A-Z0-9_]*|LC_[A-Z_]+)$"
)
_ENV_MIN_LINES = 20          # below this it is not a dump, it is a few variables
_ENV_MIN_SHARE = 0.6         # and this share of the lines has to look like one

# A row of `ls -l` output: permissions, links, owner, group, size, date, name.
_LS_ROW = re.compile(r"^[-dlbcps][-rwxstST]{9}[.@+]?\s+\d+\s+\S+\s+\S+\s+[\d,]+\s+\S+\s+\d+\s+[\d:]+\s+")
# A path line from find/ls -R output.
_PATH_ROW = re.compile(r"^(?:\.{1,2}/|/|\./)?[\w.@+-]+(?:/[\w.@+-]+)*/?$")
_LISTING_MIN_LINES = 40
_LISTING_MIN_SHARE = 0.8
_LISTING_KEEP_HEAD = 8
_LISTING_KEEP_TAIL = 4


def _named_in_command(command: str) -> List[str]:
    """Upper-case words in the command that could be variable names: `echo $FOO $BAR` names FOO and BAR."""
    names = {m.group(1).upper() for m in re.finditer(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", command)}
    names |= {m.group(1).upper() for m in re.finditer(r"\b([A-Z][A-Z0-9_]{2,})\b", command)}
    return sorted(names)


def _env_block(lines: List[str], named: set) -> Tuple[List[str], int]:
    """Filter one run of NAME=value lines: keep what matters, count the rest."""
    kept, dropped = [], 0
    for line in lines:
        name = line.split("=", 1)[0]
        if _ENV_KEEP.match(name) or name.upper() in named:
            kept.append(line)
        else:
            dropped += 1
    return kept, dropped


def compact_env(text: str, command: str = "", exit_code: Optional[int] = None) -> Optional[str]:
    """A filtered view of the environment dumps inside an output: the keys that matter, and a count.

    An agent dumps the environment to find one or two variables. The other few hundred are noise that costs
    tokens on every run, and the dump is usually one part of a composite command (`env | sort; ls -la /pkg`),
    so this works block by block and leaves everything that is not an environment dump exactly as it was.

    Kept: the keys the command names, the ones that change how a command resolves (PATH, HOME, shells,
    proxies, language runtimes) and HookBrake's own. The rest becomes one line saying how many were left
    out; the caller writes the full output to the artifact and points at it.

    A non-zero exit means the command failed and the dump is evidence about why: the shape does not apply.
    """
    if exit_code not in (None, 0):
        return None
    named = set(_named_in_command(command))
    lines = text.splitlines()
    out: List[str] = []
    changed = False
    i = 0
    while i < len(lines):
        if not _ENV_LINE.match(lines[i]):
            out.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and _ENV_LINE.match(lines[j]):
            j += 1
        block = lines[i:j]
        kept, dropped = _env_block(block, named)
        if len(block) >= _ENV_MIN_LINES and dropped >= 10:
            out.extend(kept)
            out.append(f"... [hookbrake: {dropped:,} environment variables elided; the full dump is in the raw log] ...")
            changed = True
        else:
            out.extend(block)
        i = j
    if not changed:
        return None
    result = "\n".join(out)
    return result if estimate_tokens(result) < estimate_tokens(text) else None


def _listing_block(block: List[str]) -> Tuple[List[str], int]:
    """Summarise one run of listing rows: head, counts by extension, anything that mentions trouble, tail."""
    head = block[:_LISTING_KEEP_HEAD]
    tail = block[-_LISTING_KEEP_TAIL:] if len(block) > _LISTING_KEEP_HEAD + _LISTING_KEEP_TAIL else []
    middle = block[_LISTING_KEEP_HEAD : len(block) - len(tail)] if tail else block[_LISTING_KEEP_HEAD:]
    trouble = [ln for ln in middle if _TROUBLE.search(ln)]
    counts: dict = {}
    for line in middle:
        if _TROUBLE.search(line):
            continue
        name = line.split()[-1] if _LS_ROW.match(line) else line.strip().rstrip("/")
        leaf = name.rsplit("/", 1)[-1]
        ext = ("." + leaf.rsplit(".", 1)[1].lower()) if "." in leaf else "no extension"
        counts[ext] = counts.get(ext, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
    summary = ", ".join(f"{n:,} {ext}" for ext, n in top)
    elided = len(middle) - len(trouble)
    if elided < 10:
        return block, 0
    out = head + [f"... [hookbrake: {elided:,} entries elided ({summary}); the full listing is in the raw log] ..."]
    out += trouble
    out += tail
    return out, elided


def compact_listing(text: str, command: str = "", exit_code: Optional[int] = None) -> Optional[str]:
    """A directory walk summarised to counts: how many entries, of what kind, and where they are.

    `ls -la` of a build tree or a recursive find is a list the agent navigates by, not content it reads
    line by line. Each run of listing rows keeps its head and tail, replaces the middle with counts by
    extension, and keeps any row that mentions trouble. A non-zero exit means the walk itself failed, so
    the shape does not apply.
    """
    if exit_code not in (None, 0):
        return None
    lines = text.splitlines()

    def is_row(line: str) -> bool:
        return bool(_LS_ROW.match(line) or (_PATH_ROW.match(line.strip()) and line.strip() != ""))

    out: List[str] = []
    changed = False
    i = 0
    while i < len(lines):
        if not is_row(lines[i]):
            out.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and is_row(lines[j]):
            j += 1
        block = lines[i:j]
        if len(block) >= _LISTING_MIN_LINES:
            shrunk, elided = _listing_block(block)
            if elided:
                out.extend(shrunk)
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
    ("env", compact_env),
    ("listing", compact_listing),
)


def compact_shape(text: str, command: str = "", exit_code: Optional[int] = None) -> Optional[Tuple[str, str]]:
    """First shape that parses this text and shrinks it on the token estimate: (new_text, strategy_name)."""
    for name, fn in _SHAPES:
        try:
            out = fn(text, command, exit_code)
        except Exception:  # noqa: BLE001 - a shape bug must never cost the original output
            continue
        if out is not None and estimate_tokens(out) < estimate_tokens(text):
            return out, name
    return None
