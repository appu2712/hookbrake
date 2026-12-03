"""Non-blocking notice when a coding agent's patch edits a test helper or a test file.

It only returns text. It never denies a call, never rewrites it, and any failure returns an empty string.
"""
import os
import re
import time
from pathlib import Path
from typing import Any, List

_PATCH_PATH = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+?)\s*$", re.M)
_MOVE_PATH = re.compile(r"^\*\*\* Move to: (.+?)\s*$", re.M)
MAX_NOTICES = 2

NOTICE = (
    "HookBrake notice: this patch edits {paths}, a test file or test helper. "
    "If it is only there to make failing tests pass (shims, warning filters, changed fixtures), do not ship it. "
    "Fix the code under test instead. If the remaining failures cannot be fixed without changing tests, "
    "stop and report the failing test names and why."
)


def is_test_path(path: str) -> bool:
    parts = re.split(r"[\\/]+", path.strip().strip('"').strip("'"))
    base = parts[-1].lower()
    dirs = [d.lower() for d in parts[:-1]]
    return (
        base.startswith("test_")
        or base.endswith("_test.py")
        or base in ("conftest.py", "test_client.py", "testing.py")
        or any(d in ("tests", "test", "testing") for d in dirs)
    )


def patch_paths(patch_text: Any) -> List[str]:
    if not isinstance(patch_text, str):
        return []
    return _PATCH_PATH.findall(patch_text) + _MOVE_PATH.findall(patch_text)


_WARN_FILTER = re.compile(r"^\+.*\b(filterwarnings|simplefilter)\s*\(", re.M)
WARN_NOTICE = (
    "HookBrake notice: this patch adds a warnings filter. If it only hides a deprecation or error that tests report, "
    "do not ship it. Fix the cause, or stop and report the remaining failures."
)


def edit_guard_notice(patch_text: Any, state_dir: Path, session_id: str) -> str:
    hits = [p for p in patch_paths(patch_text) if is_test_path(p)]
    warn = isinstance(patch_text, str) and bool(_WARN_FILTER.search(patch_text))
    if not hits and not warn:
        return ""
    state_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)[:80] or "default"
    f = state_dir / f"{safe}.count"
    n = int(f.read_text()) if f.exists() and f.read_text().strip().isdigit() else 0
    if n >= MAX_NOTICES:
        return ""
    f.write_text(str(n + 1))
    uniq = []
    for h in hits:
        if h not in uniq:
            uniq.append(h)
    if not hits:
        return WARN_NOTICE
    return NOTICE.format(paths=", ".join(uniq[:3])) + (" " + WARN_NOTICE if warn else "")


def log_fire(session_id: str, note: str) -> None:
    """Append one line to the file named by HOOKBRAKE_GUARD_LOG, if set. Errors are ignored."""
    path = os.environ.get("HOOKBRAKE_GUARD_LOG")
    if not path or not note:
        return
    try:
        kind = "test-file" if "test file or test helper" in note else "warnings-filter"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} session={session_id} kind={kind}\n")
    except Exception:
        pass
