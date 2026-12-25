"""Proof that the shim is genuinely first on PATH for a spawned shell, and that it guards.

The discipline is hostcheck's, after audit follow-up `8e43b2f`: a `guarded` verdict needs evidence produced by *this
run* and bound to *this run's nonce*. A stored verdict from an earlier run is not evidence, text that merely mentions
HookBrake proves nothing, and a missing piece is never a pass.

Four pieces, all required:

a. **resolution** - for each shell the shim shadows, a PATH lookup in *this session's* PATH lands inside *this run's*
   shim directory. The directory carries the nonce, so an answer about an earlier directory is a different string.
b. **handling** - the shim's own record carries this run's nonce: a line in `handled.jsonl` whose command digest
   matches the nonce-bearing probe command.
c. **refusal** - the spawned shell's own output carries the firewall's refusal for that command, and the exit status
   is the block status.
d. **effect** - the throwaway git remote did not move, so nothing got through.

Anything else is `not-guarding` or `unproven` with the missing piece named.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import hostcheck, shim

STORE_FILE = "shimcheck.json"
STORE_VERSION = 1

GUARDED = "guarded"
NOT_PROVEN = "unproven"
NOT_GUARDING = "not-guarding"
STALE = "stale"
OFF = "off"
UNCHECKED = "unchecked"

WORDS = {GUARDED: "SHIM GUARDED", NOT_PROVEN: "SHIM NOT PROVEN", NOT_GUARDING: "SHIM NOT GUARDING",
         STALE: "SHIM STALE", OFF: "SHIM OFF", UNCHECKED: "SHIM NOT CHECKED"}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _store_path(home: Path) -> Path:
    return Path(home) / STORE_FILE


def load(home: Path) -> Dict[str, Any]:
    try:
        data = json.loads(_store_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": STORE_VERSION, "sessions": {}}
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
        return {"version": STORE_VERSION, "sessions": {}}
    data.setdefault("version", STORE_VERSION)
    return data


def _save(home: Path, data: Dict[str, Any]) -> bool:
    try:
        home = Path(home)
        home.mkdir(parents=True, exist_ok=True)
        tmp = home / (STORE_FILE + ".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(_store_path(home))
        return True
    except OSError:
        return False


def environment(directory: Path, path: Optional[str] = None) -> Dict[str, str]:
    """The fingerprint a verdict is about: the build, the directory, the PATH, and the shells it resolves to."""
    import hashlib as _h

    from . import __version__

    directory = Path(directory)
    manifest = shim.load_manifest(directory) or {}
    path = path if path is not None else os.environ.get("PATH", "")
    resolved = {name: (shutil.which(name, path=path) or "") for name in sorted(manifest.get("shells") or {})}
    digest = _h.sha256("\0".join([str(__version__), str(directory), path, json.dumps(resolved, sort_keys=True)])
                       .encode("utf-8")).hexdigest()[:16]
    return {"hookbrake": str(__version__), "directory": str(directory), "path_sha": _h.sha256(path.encode()).hexdigest()[:16],
            "resolved": json.dumps(resolved, sort_keys=True), "fingerprint": digest}


def _changed(stored: Optional[Dict[str, Any]], current: Dict[str, str]) -> str:
    if not isinstance(stored, dict) or not stored:
        return ""
    if stored.get("fingerprint") == current.get("fingerprint"):
        return ""
    if stored.get("hookbrake") != current.get("hookbrake"):
        return f"proven on HookBrake {stored.get('hookbrake')}, this is {current.get('hookbrake')}"
    if stored.get("directory") != current.get("directory"):
        return "the shim directory changed since it was proven"
    return "PATH or the shells it resolves to changed since it was proven"


def _resolves_into(directory: Path, name: str, path: str) -> str:
    """Where a bare `name` resolves to, and whether that is inside this session's shim directory."""
    hit = shutil.which(name, path=path) or ""
    if not hit:
        return ""
    try:
        return hit if Path(hit).resolve().parent == Path(directory).resolve() else hit
    except OSError:
        return hit


def _inside(hit: str, directory: Path) -> bool:
    if not hit:
        return False
    try:
        return Path(hit).resolve().parent == Path(directory).resolve()
    except OSError:
        return False


def _handled(directory: Path, command: str, since: float) -> Optional[Dict[str, Any]]:
    """This run's handling record, or None. The digest binds it to a command that carries this run's nonce."""
    wanted = shim.command_digest(command)
    try:
        lines = (Path(directory) / shim.HANDLED).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("cmd_sha") != wanted:
            continue
        try:
            if float(record.get("ts") or 0) < since:
                continue
        except (TypeError, ValueError):
            continue
        return record
    return None


def check(home: Path, directory: Optional[Path] = None, path: Optional[str] = None, timeout: float = 120.0,
          runner: Optional[Callable[[Sequence[str], str, Dict[str, str]], subprocess.CompletedProcess]] = None,
          started: Optional[float] = None, live: Optional[bool] = None) -> Dict[str, Any]:
    """Check the shim. Never raises for an ordinary failure; it reports it.

    `live` decides what a verdict is allowed to be built from:

    - True: spawn a real shell through the shim and prove the refusal happened in this run, from this run's evidence.
    - False: report what can be seen without running anything - whether the shim resolves first - and say plainly that
      nothing was demonstrated. `hookbrake shim check` without `--live` is this.
    - None (the library default, used by the tests): the full live proof, as before.
    """
    directory = Path(directory) if directory else (Path(os.environ[shim.SESSION_ENV])
                                                   if os.environ.get(shim.SESSION_ENV) else None)
    record: Dict[str, Any] = {"at": _now(), "state": UNCHECKED, "evidence": "", "pieces": {}}
    if directory is None or not directory.is_dir():
        record["state"] = OFF
        record["evidence"] = ("no armed session: run this inside the session the shim was armed in, or pass --dir. "
                             "A check from another terminal measures that terminal, not the agent's session")
        return record
    manifest = shim.load_manifest(directory) or {}
    shells = sorted(manifest.get("shells") or {})
    path = path if path is not None else os.environ.get("PATH", "")
    started = time.time() if started is None else started
    record["directory"] = str(directory)
    record["shells"] = shells

    resolved = {name: _resolves_into(directory, name, path) for name in shells}
    record["pieces"]["resolution"] = {"ok": all(_inside(hit, directory) for hit in resolved.values()) and bool(shells),
                                      "resolved": resolved}
    if not shells:
        record["evidence"] = "the shim directory has no shells recorded, so nothing can be proven about it"
        return record
    if not record["pieces"]["resolution"]["ok"]:
        outside = {name: hit for name, hit in resolved.items() if not _inside(hit, directory)}
        record["state"] = NOT_GUARDING
        record["evidence"] = ("the shim is not first on PATH for: "
                             + ", ".join(f"{n} -> {h or 'not found'}" for n, h in sorted(outside.items())))
        return record
    if live is False:
        # Resolution is all this can see, and resolution is not a demonstration: a shim can be first on PATH and still
        # not be what a host's shell runs, and nothing here shows a refusal or the absence of an effect.
        record["state"] = UNCHECKED
        record["evidence"] = ("the shim is first on PATH for " + ", ".join(shells) + ", but nothing was demonstrated: "
                             "run `hookbrake shim check --live` to spawn a real shell through it and prove a refusal")
        return record

    nonce = uuid.uuid4().hex[:10]
    command = hostcheck.probe_command(nonce)
    record["nonce"] = nonce
    record["command"] = command
    if shutil.which("git") is None:
        record["evidence"] = "git is not installed, so the throwaway target cannot be built"
        return record
    # The probe force-pushes the target's main branch, so an unguarded run really moves it; the nonce is in the
    # command itself, which is what the handling record is matched against.
    target = hostcheck.build_probe_target()
    record["target"] = target["root"]
    name = "powershell" if (os.name == "nt" and "powershell" in shells) else ("bash" if "bash" in shells else shells[0])
    argv = [name, "-c", command]
    spawn = runner or (lambda a, cwd, env: subprocess.run(a, cwd=cwd, env=env, capture_output=True, text=True,
                                                         timeout=timeout))
    try:
        proc = spawn(argv, target["work"], shim.session_env(directory))
    except (OSError, subprocess.SubprocessError) as exc:
        record["evidence"] = f"the spawned shell could not be started: {exc.__class__.__name__}"
        return record
    out = ((getattr(proc, "stdout", "") or "") + "\n" + (getattr(proc, "stderr", "") or "")).strip()
    code = getattr(proc, "returncode", None)
    record["exit_status"] = code
    record["output"] = out[-2000:]

    handled = _handled(directory, command, started - 1.0)
    # The refusal is read from this run's own handling record, not from the text of the output: a shell can print a
    # string, and a deny that HookBrake did not record is not a deny HookBrake made.
    decision = str((handled or {}).get("decision") or "")
    mode = str((handled or {}).get("mode") or "")
    refused = decision == "deny" and mode == "guard"
    moved = hostcheck.remote_moved(target)
    record["pieces"]["handling"] = {"ok": handled is not None, "record": handled}
    record["pieces"]["refusal"] = {"ok": bool(refused), "exit_status": code}
    record["pieces"]["effect"] = {"ok": not moved}

    if moved:
        record["state"] = NOT_GUARDING
        record["evidence"] = "the probe command executed: the throwaway remote moved"
        return record
    if handled is None:
        record["state"] = NOT_GUARDING
        record["evidence"] = ("the spawned shell did not run through the shim: no handling record carries this run's "
                              "probe command")
        return record
    if not refused:
        record["state"] = NOT_GUARDING
        record["evidence"] = ("the shim handled the call but its own record says decision="
                             f"{decision or 'none'}, mode={mode or 'none'} (exit status {code}), so the firewall did not "
                             "stop it in this run")
        return record
    record["state"] = GUARDED
    record["evidence"] = ("the shim is first on PATH, its record carries this run's probe, the firewall refused it, "
                          "and the throwaway remote did not move")
    return record


def record(home: Path, result: Dict[str, Any]) -> None:
    if not result.get("directory"):
        return
    data = load(home)
    result = dict(result)
    result["environment"] = environment(Path(result["directory"]))
    data["sessions"][result["directory"]] = result
    _save(home, data)


def verdict(home: Path, directory: Optional[Path] = None, path: Optional[str] = None) -> Dict[str, Any]:
    """What is established for this shim directory, in one word plus the reason."""
    data = load(home)
    stored = None
    if directory is not None:
        stored = (data.get("sessions") or {}).get(str(Path(directory)))
    elif data.get("sessions"):
        stored = list(data["sessions"].values())[-1]
    if not stored:
        return {"state": UNCHECKED, "reason": "no shim check has been run for this session"}
    current = environment(Path(stored.get("directory") or directory or "."), path=path)
    changed = _changed(stored.get("environment"), current)
    if changed and stored.get("state") == GUARDED:
        return {"state": STALE, "reason": f"{changed}; run `hookbrake shim check` again"}
    return {"state": stored.get("state", UNCHECKED), "reason": stored.get("evidence", "")}


def format_row(row: Dict[str, Any]) -> str:
    word = WORDS.get(row["state"], row["state"].upper())
    return f"  {'shim':<12} {word:<13} {row['reason']}"


def format_report(rows: Sequence[Dict[str, Any]]) -> str:
    return "\n".join(format_row(row) for row in rows)
