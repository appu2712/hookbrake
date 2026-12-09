"""Antigravity auto-wrap: rewrite a run_command call so it runs through `hookbrake wrap`.

Antigravity's PreToolUse hook may return an `overwrite` object that is merged into the tool arguments. HookBrake uses it to run each
shell command through `hookbrake wrap`, so the model does not have to type the prefix. The original command text is written
byte-exact to a file and run with `wrap --cmd-file`, so pipes, quotes and newlines are not re-parsed.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

LAUNCH_CODE = "import sys;sys.path[:]=[p for p in sys.path if p];from hookbrake.cli import main;sys.exit(main())"
_DISABLE_ENV = "HOOKBRAKE_NO_AUTOWRAP"


def _quote(text: str) -> str:
    """Single-quote for both bash and PowerShell (a single quote inside is doubled for PowerShell, escaped for bash)."""
    if os.name == "nt":
        return "'" + text.replace("'", "''") + "'"
    return "'" + text.replace("'", "'\\''") + "'"


def already_wrapped(command: str) -> bool:
    low = command.lower()
    return "hookbrake" in low and ("wrap" in low or " hook " in low)


def rewrite_run_command(
    args: Dict[str, Any], *, session_id: str, cmds_dir: Path, python: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Return the `overwrite` object for a run_command call, or None to leave the call alone."""
    if os.environ.get(_DISABLE_ENV):
        return None
    command = args.get("CommandLine")
    if not isinstance(command, str) or not command.strip():
        return None
    if args.get("IsDaemon") or already_wrapped(command):
        return None  # background servers must stream; never wrap twice
    try:
        data = command.encode("utf-8")
        name = hashlib.sha256(data).hexdigest()[:20] + ".cmd"
        cmds_dir.mkdir(parents=True, exist_ok=True)
        path = cmds_dir / name
        path.write_bytes(data)
    except (OSError, UnicodeEncodeError):
        return None  # fail open to the plain command: the hook never breaks the host
    exe = python or sys.executable or "python"
    amp = "& " if os.name == "nt" else ""
    new = f"{amp}{_quote(exe)} -c {_quote(LAUNCH_CODE)} wrap --session {_quote(session_id)} --cmd-file {_quote(str(path))}"
    return {"CommandLine": new}
