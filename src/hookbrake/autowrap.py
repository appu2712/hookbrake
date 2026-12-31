"""Antigravity auto-wrap: rewrite a run_command call so it runs through `hookbrake wrap`.

Antigravity's PreToolUse hook may return an `overwrite` object that is merged into the tool arguments. HookBrake uses it to run each
shell command through `hookbrake wrap`, so the model does not have to type the prefix. The original command text is written
byte-exact to a file and run with `wrap --cmd-file`, so pipes, quotes and newlines are not re-parsed.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

LAUNCH_CODE = "import sys;sys.path[:]=[p for p in sys.path if p];from hookbrake.cli import main;sys.exit(main())"
_DISABLE_ENV = "HOOKBRAKE_NO_AUTOWRAP"


def _quote(text: str) -> str:
    """Single-quote for both bash and PowerShell (a single quote inside is doubled for PowerShell, escaped for bash)."""
    if os.name == "nt":
        return "'" + text.replace("'", "''") + "'"
    return "'" + text.replace("'", "'\\''") + "'"


def already_wrapped(command: str) -> bool:
    low = command.lower()
    if "hookbrake" in low and ("wrap" in low or " hook " in low):
        return True
    # The short form is `hbw <token>`: the shim's own name is the marker, and a rewrite of a rewrite
    # would double-wrap every guarded call.
    first = command.strip().strip("&").strip().split(" ", 1)[0].strip("'\"")
    return os.path.basename(first).lower() in ("hbw", "hbw.exe")


def shim_on_path() -> Optional[str]:
    """The `hbw` console script, when this host can find it.

    A GUI-launched host can start with a PATH that has no user bin directory, so this is a check and
    not an assumption: when it returns nothing the rewrite falls back to the python launcher, which
    needs nothing but the interpreter path.
    """
    if os.environ.get("HOOKBRAKE_NO_SHIM"):
        return None
    return shutil.which("hbw")


def cmds_dir_for(config, cwd=None) -> Path:
    """Where a rewrite's command file lives: one place, computed once, used by the writer and the reader.

    In the workspace, because the process that has to read it runs inside the host's sandbox, which commonly makes
    everything outside the working tree read-only. The global home is the fallback when the workspace cannot be
    written either, and the reader searches both (`candidate_cmds_dirs`).
    """
    from .config import workspace_state_dir

    in_tree = workspace_state_dir(cwd)
    if in_tree is not None:
        return Path(in_tree) / "cmds"
    return Path(config.artifacts_dir).parent / "cmds"


def ensure_cmds_dir(directory: Path) -> None:
    """Create the token directory, and keep git out of it when it is the in-workspace one."""
    directory.mkdir(parents=True, exist_ok=True)
    parent = directory.parent
    if directory.name == "cmds" and parent.name == ".hookbrake":
        ignore = parent / ".gitignore"
        if not ignore.exists():
            try:
                ignore.write_text("*\n", encoding="utf-8")
            except OSError:
                pass
        try:
            import os as _os

            if _os.name == "posix":
                _os.chmod(parent, 0o700)
        except OSError:
            pass


def candidate_cmds_dirs(config) -> List[Path]:
    """Every directory a token could plausibly be in, the configured one first.

    A token is a hash of the command text, so any directory holding `<token>.cmd` is authoritative: there is nothing
    to verify against and nothing to choose between. The list exists because the hook and the shim can resolve
    different state homes when the host runs one of them inside a sandbox with its own HOME - the hook writes under
    one home, and the shim that runs the command looks under another. The token files themselves are the proof of
    which home is the right one, so a miss in the configured home is not a failure, it is the next place to look.
    """
    import os
    from pathlib import Path as _Path

    dirs: List[Path] = [cmds_dir_for(config), Path(config.artifacts_dir).parent / "cmds"]
    for name in ("HOOKBRAKE_HOME",):
        value = os.environ.get(name)
        if value:
            dirs.append(_Path(value) / "cmds")
    home = _Path(os.path.expanduser("~"))
    dirs.append(home / ".hookbrake" / "cmds")
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        dirs.append(_Path(xdg) / "hookbrake" / "cmds")
    dirs.append(home / ".local" / "state" / "hookbrake" / "cmds")
    # One state directory per home directory under /var/tmp, so a sandbox with a different HOME writes under a
    # different tag. Any tag this user owns is a place the hook could have written, so every one is a candidate.
    try:
        uid = os.getuid()
    except AttributeError:                     # pragma: no cover - non-POSIX without getuid
        uid = None
    if uid is not None:
        root = _Path("/var/tmp") / f"hookbrake-{uid}"
        try:
            for child in sorted(root.iterdir()):
                dirs.append(child / "cmds")
        except OSError:
            pass
    seen, out = set(), []
    for d in dirs:
        try:
            key = str(d.resolve())
        except OSError:
            key = str(d)
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def find_token_file(token: str, config) -> Tuple[Optional[Path], List[Path]]:
    """The token's command file and the directories that were searched, in order."""
    searched = candidate_cmds_dirs(config)
    for directory in searched:
        candidate = directory / f"{token}.cmd"
        try:
            if candidate.is_file():
                return candidate, searched
        except OSError:
            continue
    return None, searched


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
        name = hashlib.sha256(data).hexdigest()[:12] + ".cmd"
        ensure_cmds_dir(cmds_dir)
        path = cmds_dir / name
        path.write_bytes(data)
        # The shim is invoked as `hbw <token>`, so the session id the hook recorded the rewrite under has to travel with
        # the token or the wrapper's run cannot be joined to it. Without this the two halves of the rewrite path land
        # under different session ids and "issued" and "ran" can never be tied together.
        try:
            (cmds_dir / (path.stem + ".session")).write_text(session_id, encoding="utf-8")
        except OSError:
            pass
    except (OSError, UnicodeEncodeError):
        return None  # fail open to the plain command: the hook never breaks the host
    token = path.stem
    shim = shim_on_path()
    if shim:
        # The shim resolves the token to the same file and calls the same entry point. The rewrite is
        # `hbw <token>` (~17 characters) instead of the launcher (~205), on every guarded call.
        amp = "& " if os.name == "nt" else ""
        return {"CommandLine": f"{amp}{_quote(shim)} {token}"}
    exe = python or sys.executable or "python"
    amp = "& " if os.name == "nt" else ""
    new = f"{amp}{_quote(exe)} -c {_quote(LAUNCH_CODE)} wrap --session {_quote(session_id)} --cmd-file {_quote(str(path))}"
    return {"CommandLine": new}
