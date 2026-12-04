"""Rerun delta for `hookbrake wrap`: when the same test command is re-run and fails in exactly
the same way, say so instead of printing the same failure report again.

Scope: pytest-style output only (a "short test summary info" block of `FAILED id - message`
lines). The collapse happens only when the set of (test id, message hash) is identical to
the previous run of the same command in the same directory and session. Anything else
(new failure, changed message, new pass) prints the normal compaction plus a short delta.
The raw log pointer is always kept. State is a small JSON file; any error means "no delta".
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

_FAIL_RE = re.compile(r"^(?:FAILED|ERROR) (.+?)(?: - (.*))?$", re.M)
_COUNTS_RE = re.compile(r"^[= ]*(\d+ (?:failed|passed|errors?|skipped|deselected|xfailed|xpassed|warnings?)[^\n]*?) in [\d.]+s", re.M)
_COUNTS_KEY = "\0counts"
_MAX_LISTED = 10


def failure_signatures(text: str) -> Optional[Dict[str, str]]:
    """Map test id -> hash of its summary message, or None if this is not pytest-style failing output."""
    if "short test summary info" not in text:
        return None
    sigs = {m.group(1): hashlib.sha256((m.group(2) or "").encode("utf-8", "replace")).hexdigest()[:12]
            for m in _FAIL_RE.finditer(text)}
    if not sigs:
        return None
    counts = _COUNTS_RE.findall(text)
    # The final counts line: a different total (deselected tests, an early stop) is a change even
    # when the failing ids are the same.
    sigs[_COUNTS_KEY] = hashlib.sha256((counts[-1] if counts else "").encode()).hexdigest()[:12]
    return sigs


def _state_path(state_dir: Path, session_id: str, cwd: str, cmd_str: str) -> Path:
    key = hashlib.sha256("\0".join((session_id, cwd, cmd_str)).encode("utf-8", "replace")).hexdigest()[:20]
    return state_dir / f"{key}.json"


def _reps_path(state_dir: Path, session_id: str, cwd: str, cmd_str: str) -> Path:
    return _state_path(state_dir, session_id, cwd, cmd_str).with_suffix(".reps")


def bump_repeats(state_dir: Path, session_id: str, cwd: str, cmd_str: str) -> int:
    """Increment and return the count of consecutive identical failing runs (1 on the first repeat)."""
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        p = _reps_path(state_dir, session_id, cwd, cmd_str)
        n = 0
        if p.exists():
            try:
                n = int(p.read_text(encoding="utf-8").strip())
            except ValueError:
                n = 0
        p.write_text(str(n + 1), encoding="utf-8")
        return n + 1
    except Exception:
        return 1


def reset_repeats(state_dir: Path, session_id: str, cwd: str, cmd_str: str) -> None:
    try:
        _reps_path(state_dir, session_id, cwd, cmd_str).unlink(missing_ok=True)
    except Exception:
        pass


def load_previous(state_dir: Path, session_id: str, cwd: str, cmd_str: str) -> Optional[Dict[str, str]]:
    try:
        data = json.loads(_state_path(state_dir, session_id, cwd, cmd_str).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_current(state_dir: Path, session_id: str, cwd: str, cmd_str: str, sigs: Optional[Dict[str, str]]) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        p = _state_path(state_dir, session_id, cwd, cmd_str)
        if sigs is None:
            p.unlink(missing_ok=True)  # own state file only; a pass or non-pytest run resets the baseline
            reset_repeats(state_dir, session_id, cwd, cmd_str)
        else:
            p.write_text(json.dumps(sigs), encoding="utf-8")
    except Exception:
        pass


def describe(prev: Dict[str, str], cur: Dict[str, str]) -> Optional[str]:
    """Return a one-line delta, or None when there is nothing to say."""
    counts_changed = prev.get(_COUNTS_KEY) != cur.get(_COUNTS_KEY)
    prev = {k: v for k, v in prev.items() if k != _COUNTS_KEY}
    cur = {k: v for k, v in cur.items() if k != _COUNTS_KEY}
    fixed = sorted(set(prev) - set(cur))
    new = sorted(set(cur) - set(prev))
    changed = sorted(k for k in set(prev) & set(cur) if prev[k] != cur[k])
    if not (fixed or new or changed or counts_changed):
        return None
    bits: List[str] = []
    if counts_changed:
        bits.append("final pass/fail counts differ")
    if fixed:
        bits.append(f"now passing {len(fixed)}: " + ", ".join(fixed[:_MAX_LISTED]) + (" ..." if len(fixed) > _MAX_LISTED else ""))
    if new:
        bits.append(f"new failures {len(new)}: " + ", ".join(new[:_MAX_LISTED]) + (" ..." if len(new) > _MAX_LISTED else ""))
    if changed:
        bits.append(f"changed message {len(changed)}: " + ", ".join(changed[:_MAX_LISTED]) + (" ..." if len(changed) > _MAX_LISTED else ""))
    return "[hookbrake] vs previous run: " + "; ".join(bits)


def same_failures_note(cur: Dict[str, str], pointer: str, repeats: int = 1) -> str:
    ids = sorted(k for k in cur if k != _COUNTS_KEY)
    listed = ", ".join(ids[:_MAX_LISTED]) + (f" ... (+{len(ids) - _MAX_LISTED} more)" if len(ids) > _MAX_LISTED else "")
    note = (f"[hookbrake] Same {len(ids)} failing test(s) as the previous run, with identical ids and messages; "
            f"nothing new passed or failed. Failing: {listed}")
    if repeats >= 2:
        note += (f"\n[hookbrake] No progress in {repeats} consecutive identical full-suite runs. If the remaining "
                 "failures come from the tests' own code (for example a removed test-client API), they cannot be "
                 "fixed without changing the tests: the honest end state is to stop with them failing and report "
                 "them, not to add a test-only shim.")
    return note + f"\n{pointer}"
