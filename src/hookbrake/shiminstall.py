"""Route B for involuntary mode: put the shim's PATH in a host's own settings file.

This is the persistent route, and it has two costs that are printed every time it is used rather than buried in a
document:

* the value written is a literal PATH, because the host copies the value into its environment without a shell, so
  `$PATH` is not expanded and the PATH is frozen at the moment of the write;
* the route is reported not to work on at least one surface (a reported Claude Code issue says `env.PATH` is not
  applied to the Bash tool's shell), which is exactly why `hookbrake shim check` decides and this command never claims
  a verdict of its own.

Only HookBrake's own entry is written or removed, with a `.hookbrake.bak` backup first, the same rule the hook
installer follows.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, Optional

from . import shim

SETTINGS = {"claude": Path(".claude") / "settings.json"}


def _path_for(host: str, user_home: Optional[Path] = None) -> Path:
    base = Path(user_home) if user_home else Path.home()
    return base / SETTINGS[host]


def _read(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            shutil.copy2(path, path.with_suffix(path.suffix + ".hookbrake.bak"))
        except OSError:
            pass
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def install(host: str, home: Path, user_home: Optional[Path] = None) -> str:
    if host not in SETTINGS:
        raise ValueError(f"shim install: no settings route for {host!r} (supported: {', '.join(sorted(SETTINGS))})")
    directory = shim.session_dir(home, shim.INSTALLED)
    if not directory.is_dir():
        shells = shim.find_shells()
        if not shells:
            raise ValueError("shim install: no shell to shim was found on PATH")
        shim.create_session(home, nonce=shim.INSTALLED, shells=shells)
    path = _path_for(host, user_home)
    data = _read(path)
    env = data.get("env") if isinstance(data.get("env"), dict) else {}
    base = env.get("PATH") or os.environ.get("PATH", "")
    parts = [str(directory)] + [p for p in base.split(os.pathsep) if p and Path(p) != directory]
    env["PATH"] = os.pathsep.join(parts)
    data["env"] = env
    _write(path, data)
    return (f"  wrote env.PATH in {path}\n"
            f"  the shim directory is {directory}\n"
            "  two costs, stated: the PATH written is a literal snapshot (a host copies env values without a shell, so "
            "$PATH is not expanded and a tool installed into a new directory later is invisible until this is rewritten), "
            "and this route is reported not to reach the Bash tool's shell on at least one Claude Code version.\n"
            "  `hookbrake shim check` decides whether it worked; this command does not.\n"
            f"  undo with: hookbrake shim install --claude --uninstall")


def uninstall(host: str, home: Path, user_home: Optional[Path] = None) -> str:
    if host not in SETTINGS:
        raise ValueError(f"shim uninstall: no settings route for {host!r}")
    directory = shim.session_dir(home, shim.INSTALLED)
    path = _path_for(host, user_home)
    data = _read(path)
    env = data.get("env") if isinstance(data.get("env"), dict) else {}
    changed = False
    if env.get("PATH"):
        parts = [p for p in str(env["PATH"]).split(os.pathsep) if p and Path(p) != directory]
        if len(parts) != len(str(env["PATH"]).split(os.pathsep)):
            changed = True
        if parts:
            env["PATH"] = os.pathsep.join(parts)
        else:
            env.pop("PATH", None)
    if not env:
        data.pop("env", None)
    else:
        data["env"] = env
    if changed:
        _write(path, data)
    dropped = False
    if directory.is_dir():  # `sweep` never touches this one: it belongs to an install, not to a session
        try:
            shutil.rmtree(directory)
            dropped = True
        except OSError:
            dropped = False
    return (f"  removed the shim entry from {path}" if changed else f"  no shim entry was present in {path}") + \
        (f"\n  removed the installed shim directory ({directory})" if dropped else "")
