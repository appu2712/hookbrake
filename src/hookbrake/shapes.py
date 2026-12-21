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


_TROUBLE = re.compile(
    r"error|fail|warn|exception|traceback|panic|fatal|denied|refused|timeout|timed out|crash|backoff|"
    r"unhealthy|notready|pending|evicted|oom|degraded|restart",
    re.IGNORECASE,
)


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
    # The caller compares the candidate with the original; a shape does not veto itself on a token count.
    return result if len(result) < len(text) else None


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
    # The caller compares the candidate with the original; a shape does not veto itself on a token count.
    return result if len(result) < len(text) else None


SHAPE_PRESERVATION = {"json": "lexical-lossless", "diff": "lossy", "table": "lossy",
                      "diagnostics": "diagnostic-facts",
                      # both keep the elided part recoverable in the artifact and say so in the output
                      "env": "stated-omission", "listing": "stated-omission"}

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
    ("env", compact_env),
    ("listing", compact_listing),
)


def compact_shape(text: str, command: str = "", exit_code: Optional[int] = None) -> Optional[Tuple[str, str]]:
    """First shape that parses this text and produces a shorter document: (candidate_text, strategy_name).

    Generation only. The caller may pass the candidate on to the controller, which decides whether emitting it
    pays; a shape no longer vetoes its own candidate on a heuristic token count.
    """
    for name, fn in _SHAPES:
        try:
            out = fn(text, command, exit_code) if name in ("env", "listing") else fn(text)
        except Exception:  # noqa: BLE001 - a shape bug must never cost the original output
            continue
        if out is not None and len(out) < len(text):
            return out, name
    return None


def shape_preservation(name: str) -> str:
    """How much of the original a shape's candidate provably keeps."""
    return SHAPE_PRESERVATION.get(name, "lossy")
