"""Involuntary mode: a session-scoped PATH shim for the shells an agent spawns.

Design and the honest bypass list: docs/audit/involuntary-mode-design.md. Three rules this module is built around,
and each one has a test:

* **The firewall always runs.** Every `-c` invocation goes through it, whatever the environment says. An agent that
  exports a depth marker, sets a wrapped marker, unsets the session marker or writes a fake guard record still gets
  the same decision. The markers below can suppress the *output pipeline* and the *accounting*, never the check.
* **Recursion is impossible without a marker.** The shim executes the absolute path of the real shell it was built
  against, so a `bash -c` inside a guarded `bash -c` cannot come back to the shim through PATH.
* **Nothing outside the armed process tree changes.** The launcher edits its own environment and execs. There is no
  PATH edit on disk to leave behind, so a crash cannot produce a shell that cannot find its own tools.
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
from typing import Any, Dict, List, Optional, Sequence, Tuple

#: The armed session's shim directory. It is the directory, not a bare nonce: the shim and the wrapper both need to
#: find the same place, and a path cannot be mistaken for a different session's.
SESSION_ENV = "HOOKBRAKE_SHIM_SESSION"
#: A nonce naming an enclosing guard pass that is holding this command's output. Only ever used to suppress
#: compaction and the second retrieve handle - never the firewall.
GUARD_ENV = "HOOKBRAKE_GUARD_NONCE"
#: Set by `wrap` in the child's environment: an enclosing guard exists and owns redaction and compaction.
WRAPPED_ENV = "HOOKBRAKE_WRAPPED"

MANIFEST = "session.json"
HANDLED = "handled.jsonl"
OWNER = "owner.pid"
#: The name `shim install` uses for the persistent (settings-file) session, so re-running it is idempotent.
INSTALLED = "installed"

#: How much of a script file the firewall reads when the shell is asked to run one. Past this the file is not read and
#: the call passes through with a note: a bound on the work, stated rather than silent.
MAX_SCRIPT_BYTES = 1_048_576
#: Lines kept in `handled.jsonl`. The self-check reads the newest lines; nothing else needs history.
MAX_HANDLED_LINES = 200

POSIX_SHELLS = ("bash", "sh", "zsh")
WINDOWS_SHELLS = ("bash", "sh", "zsh", "powershell", "pwsh", "cmd")


def shell_names() -> Tuple[str, ...]:
    return WINDOWS_SHELLS if os.name == "nt" else POSIX_SHELLS


def shim_filename(name: str) -> str:
    """The file a shell's shim is written to.

    Windows cannot execute a shebang script, so a Windows shim is a `.cmd` beside the shell's name; POSIX gets the bare
    name. The manifest records what was written, so a reader never has to guess the extension - and a shell is only
    named in the manifest if its file exists.
    """
    return f"{name}.cmd" if os.name == "nt" else name


def shim_path(directory: Path, name: str) -> Path:
    return Path(directory) / shim_filename(name)


def shim_root(home: Path) -> Path:
    return Path(home) / "shim"


def session_dir(home: Path, nonce: str) -> Path:
    return shim_root(home) / nonce


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ----------------------------------------------------------------------------------------------------------------
# Finding the real shells, and writing the shims
# ----------------------------------------------------------------------------------------------------------------

def _is_our_shim(path: str) -> bool:
    """Is this executable one of our own shim files? A launcher started inside a session must not shadow itself."""
    parent = Path(path).parent
    return parent.name != "" and parent.parent.name == "shim"


def find_shells(path: Optional[str] = None) -> Dict[str, str]:
    """The absolute path of each shell this platform has, skipping our own shims."""
    search = path if path is not None else os.environ.get("PATH", "")
    found: Dict[str, str] = {}
    for name in shell_names():
        hit = shutil.which(name, path=search)
        if hit and not _is_our_shim(hit):
            found[name] = str(Path(hit).resolve())
    return found


def _launch_code() -> str:
    """The pinned-interpreter launcher, with this package's root on the path.

    Same shape as the hook launcher in installer.py, and for the same reason: the shim must run this installation,
    not whatever a PATH lookup happens to find, and the project directory must not be importable ahead of it.
    """
    root = str(Path(__file__).resolve().parents[1])
    return ("import sys;sys.path[:]=[p for p in sys.path if p];"
            f"sys.path.insert(0, {root!r});from hookbrake.cli import main;sys.exit(main())")


def _quote_posix(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def posix_shim_text(name: str, real: str, python: str, directory: str) -> str:
    """A `/bin/sh` shim. The shebang is an absolute path, so the shim cannot recurse into itself.

    The passthrough path never starts Python: one `test` and one `exec`, so an unarmed shell costs nothing measurable.
    """
    return (
        "#!/bin/sh\n"
        f"# HookBrake shim for {name}. Generated; do not edit.\n"
        "# Design and the bypass list: docs/audit/involuntary-mode-design.md\n"
        f"HB_REAL={_quote_posix(real)}\n"
        f"HB_DIR={_quote_posix(directory)}\n"
        f"HB_PY={_quote_posix(python)}\n"
        "if [ ! -x \"$HB_REAL\" ]; then\n"
        "  echo \"hookbrake: the shell this shim replaced is no longer executable: $HB_REAL\" >&2\n"
        "  exit 126\n"
        "fi\n"
        "exec \"$HB_PY\" -c " + _quote_posix(_launch_code()) +
        " shim exec --dir \"$HB_DIR\" --as " + name + " --real \"$HB_REAL\" -- \"$@\"\n"
    )


def windows_shim_text(name: str, real: str, python: str) -> str:
    """A `.cmd` shim, the same form the installer writes for a Windows launcher (`_windows_launcher_text`)."""
    code = _launch_code().replace('"', '""')
    return ("@echo off\r\n"
            "rem HookBrake shim for " + name + ". Generated; do not edit.\r\n"
            f'"{python}" -c "{code}" shim exec --dir "%~dp0" --as {name} --real "{real}" -- %*\r\n')


def create_session(home: Path, nonce: Optional[str] = None, shells: Optional[Dict[str, str]] = None,
                   python: Optional[str] = None, owner_pid: Optional[int] = None) -> Dict[str, Any]:
    """Write one session directory: a manifest, an owner pid, and one shim per shell this machine has."""
    nonce = nonce or uuid.uuid4().hex[:12]
    directory = session_dir(home, nonce)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        directory.chmod(0o700)
    except OSError:
        pass
    found = dict(shells if shells is not None else find_shells())
    exe = python or sys.executable or "python"
    shims: Dict[str, str] = {}
    written: Dict[str, str] = {}
    for name, real in found.items():
        path = shim_path(directory, name)
        try:
            if os.name == "nt":
                path.write_text(windows_shim_text(name, real, exe), encoding="utf-8", newline="")
            else:
                path.write_text(posix_shim_text(name, real, exe, str(directory)), encoding="utf-8")
                path.chmod(0o755)
        except OSError:
            # A shell whose shim could not be written is not named in the manifest: a session that believes it is
            # routed through a shim that does not exist is worse than one that knows that shell is not covered.
            continue
        written[name] = real
        shims[name] = path.name
    found = written
    manifest = {"nonce": nonce, "created": _now(), "owner_pid": int(owner_pid or os.getpid()),
                "shells": found, "shims": shims, "python": exe, "version": 1}
    (directory / MANIFEST).write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    (directory / OWNER).write_text(str(manifest["owner_pid"]), encoding="utf-8")
    return manifest


def load_manifest(directory: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads((Path(directory) / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def session_env(directory: Path, base: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """The environment a host must inherit for its shells to resolve through the shim."""
    env = dict(base if base is not None else os.environ)
    directory = Path(directory)
    existing = env.get("PATH", "")
    parts = [str(directory)] + [p for p in existing.split(os.pathsep) if p and Path(p) != directory]
    env["PATH"] = os.pathsep.join(parts)
    env[SESSION_ENV] = str(directory)
    return env


def pid_alive(pid: int) -> bool:
    """Is this process still running?

    On Windows this must not use `os.kill(pid, 0)`. That is not a liveness probe there: Python maps signal 0 to
    CTRL_C_EVENT and delivers it to the target's process group, so a liveness check could interrupt - or kill - the
    user's own session, or the host that called it. The matrix caught exactly that: every test passed and the job then
    died with a KeyboardInterrupt. Windows is asked through tasklist instead, which only looks.
    """
    if pid <= 0:
        return False
    if os.name == "nt":
        return _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except (OSError, AttributeError, ValueError):
        return False
    return True


def _windows_pid_alive(pid: int) -> bool:
    try:  # no dependency on psutil: tasklist is on every Windows install
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=10)
        return str(pid) in (out.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


def _ppid_of(pid: int) -> Optional[int]:
    if sys.platform.startswith("linux"):
        try:
            fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()
            return int(fields[1])
        except (OSError, IndexError, ValueError):
            return None
    try:
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
        return int((out.stdout or "").strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def is_ancestor(candidate: int, of: int = 0, depth: int = 64) -> bool:
    """Is `candidate` an ancestor of this process? False when it cannot be established, which is the safe answer."""
    current = of or os.getpid()
    for _ in range(depth):
        parent = _ppid_of(current)
        if not parent or parent <= 1:
            return False
        if parent == candidate:
            return True
        current = parent
    return False


# ----------------------------------------------------------------------------------------------------------------
# What the shell was asked to run
# ----------------------------------------------------------------------------------------------------------------

def _decode_powershell_encoded(value: str) -> Optional[str]:
    """`-EncodedCommand` is base64 of UTF-16LE. A payload hidden this way is still a command, so it is read."""
    import base64

    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), validate=False)
    except (ValueError, TypeError):
        return None
    for encoding in ("utf-16-le", "utf-8"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if text.strip():
            return text
    return None


def classify(name: str, argv: Sequence[str]) -> Tuple[str, str]:
    """What this invocation is: ("guard", text), ("script", path) or ("passthrough", "").

    `guard` is the `-c` family, the form every host uses. `script` is a file path the shell was asked to run: its text
    is checked as text and the shell then runs it natively, so the firewall runs and nothing is captured. Everything
    else - an interactive shell, a shell reading its script from stdin - passes through, because capturing its output
    would break the terminal it is attached to.
    """
    args = list(argv)
    lowered = name.lower()
    if lowered in ("cmd", "cmd.exe"):
        for i, token in enumerate(args):
            if token.lower() in ("/c", "/k"):
                return ("guard", " ".join(args[i + 1:])) if i + 1 < len(args) else ("passthrough", "")
        return ("passthrough", "")
    if lowered in ("powershell", "powershell.exe", "pwsh", "pwsh.exe"):
        i = 0
        while i < len(args):
            token = args[i]
            low = token.lower()
            if low in ("-encodedcommand", "-enc", "-e") and i + 1 < len(args):
                decoded = _decode_powershell_encoded(args[i + 1])
                return ("guard", decoded) if decoded else ("passthrough", "")
            if low in ("-command", "-c") and i + 1 < len(args):
                return ("guard", " ".join(args[i + 1:]))
            if not token.startswith("-"):
                return ("script", token) if Path(token).is_file() else ("passthrough", "")
            i += 1
        return ("passthrough", "")
    # POSIX shells: a flag cluster containing `c` takes the next argument as the command string.
    i = 0
    while i < len(args):
        token = args[i]
        if token == "--":
            break
        if token.startswith("-") and len(token) > 1:
            if not token.startswith("--") and "c" in token[1:]:
                return ("guard", args[i + 1] if i + 1 < len(args) else "")
            i += 1
            continue
        if Path(token).is_file():
            return ("script", token)
        return ("passthrough", "")
    return ("passthrough", "")


# ----------------------------------------------------------------------------------------------------------------
# The record the self-check reads, and the record that proves an enclosing guard exists
# ----------------------------------------------------------------------------------------------------------------

def _append_bounded(path: Path, record: Dict[str, Any], limit: int = MAX_HANDLED_LINES) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        lines.append(json.dumps(record, sort_keys=True))
        if len(lines) > limit:
            lines = lines[-limit:]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def command_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def note_handled(directory: Path, *, shell: str, real: str, mode: str, decision: str, text: str,
                 pid: Optional[int] = None) -> None:
    """Record that this shim handled a call. Never the command text: a digest is enough to bind a check to a run."""
    nonce = Path(directory).name
    _append_bounded(Path(directory) / HANDLED, {
        "at": _now(), "ts": time.time(), "nonce": nonce, "pid": int(pid or os.getpid()),
        "shell": shell, "real": real, "mode": mode, "decision": decision, "cmd_sha": command_digest(text),
    })


def write_guard_record(directory: Path, nonce: str, pid: Optional[int] = None) -> bool:
    """Declare that a guard pass is running and owns this command's output."""
    try:
        path = Path(directory) / f"guard-{nonce}.json"
        path.write_text(json.dumps({"pid": int(pid or os.getpid()), "at": _now(), "nonce": nonce}),
                        encoding="utf-8")
        return True
    except OSError:
        return False


def enclosing_guard(directory: Optional[Path], env: Optional[Dict[str, str]] = None) -> Optional[Dict[str, Any]]:
    """The enclosing guard pass, when one can be *shown* to exist.

    A marker alone is not evidence: an agent can set any variable. The marker must name a record inside this session's
    own directory, the pid in that record must be alive, and - where this platform can be asked - that pid must be an
    ancestor of this process. Anything else returns None, which means the full guard runs: a forged marker is guarded,
    not trusted.
    """
    env = dict(env if env is not None else os.environ)
    nonce = env.get(GUARD_ENV) or ""
    if not nonce or directory is None:
        return None
    try:
        record = json.loads((Path(directory) / f"guard-{nonce}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or str(record.get("nonce")) != nonce:
        return None
    try:
        pid = int(record.get("pid"))
    except (TypeError, ValueError):
        return None
    if not pid_alive(pid) or pid == os.getpid():
        return None
    if os.name != "nt" and not is_ancestor(pid):
        return None
    return record


# ----------------------------------------------------------------------------------------------------------------
# Running one shim invocation
# ----------------------------------------------------------------------------------------------------------------

def _session_id(directory: Path, cwd: str) -> str:
    """One loop-breaker scope per session and working tree, the same shape `wrap`'s CLI default uses."""
    from . import session_identity as si

    return si.derive(None, cwd, integration="shim", invocation_id=Path(directory).name).scope_id


def _firewall(text: str, cwd: str):
    from .adapters import HarnessType, HookEvent
    from .config import load_config
    from .firewall import check_pre_tool_firewall

    event = HookEvent(harness=HarnessType.GENERIC, phase="pre_tool", session_id=_session_id(Path(cwd), cwd),
                      tool_name="Bash", tool_input={"command": text}, cwd=cwd)
    try:
        cfg = load_config(cwd)
    except Exception:  # noqa: BLE001 - a broken config falls back to the defaults, exactly as the hook path does
        from .config import HookBrakeConfig
        cfg = HookBrakeConfig()
    return check_pre_tool_firewall(event, cfg), cfg


def _record_deny(cwd: str, session_id: str, rule: str) -> None:
    try:
        from .wrapper import _open_state_store
        from .config import load_config

        store = _open_state_store(load_config(cwd), cwd)
        if store is not None:
            store.record_metric(session_id, "firewall_blocked", reason=rule)
    except Exception:  # noqa: BLE001 - accounting must never change a decision
        pass


def _spawn(real: str, shell: str, argv: Sequence[str], exec_: bool) -> int:
    """Become the real shell. On POSIX this replaces the process, so pid, fds, signals and exit code are the shell's."""
    if os.name != "nt" and exec_:
        os.execv(real, [shell, *list(argv)])
        return 126  # unreachable
    try:
        return subprocess.run([real, *list(argv)]).returncode
    except OSError as exc:
        sys.stderr.write(f"hookbrake: could not start {real}: {exc.__class__.__name__}\n")
        return 126


def _script_text(path: str) -> Optional[str]:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    if len(data) > MAX_SCRIPT_BYTES:
        return None
    try:
        return data.decode("utf-8", errors="replace").lstrip("\ufeff")
    except Exception:  # noqa: BLE001
        return None


def run(shell: str, argv: Sequence[str], *, directory: Optional[Path] = None, real: Optional[str] = None,
        exec_: bool = True) -> int:
    """One shim invocation: decide, check, then run the real shell.

    The check runs on every `-c` text, unconditionally. What an enclosing guard can suppress is the output pipeline
    (compaction, the second retrieve handle) and the second accounting row - never the decision.
    """
    directory = Path(directory) if directory else None
    manifest = load_manifest(directory) if directory else None
    real = real or (manifest or {}).get("shells", {}).get(shell) or shutil.which(shell)
    if not real:
        sys.stderr.write(f"hookbrake: the shim for {shell} cannot find the real shell to run\n")
        return 126
    mode, payload = classify(shell, argv)
    cwd = os.getcwd()

    if mode == "passthrough":
        if directory is not None:
            note_handled(directory, shell=shell, real=real, mode="passthrough", decision="not-guarded", text="")
        return _spawn(real, shell, argv, exec_)

    if mode == "script":
        text = _script_text(payload)
        if text is None:
            sys.stderr.write(f"hookbrake: {payload} is unreadable or over {MAX_SCRIPT_BYTES} bytes, so it was not "
                             "checked; the shell ran it unguarded.\n")
            if directory is not None:
                note_handled(directory, shell=shell, real=real, mode="script-unchecked", decision="not-guarded",
                             text=payload)
            return _spawn(real, shell, argv, exec_)
        result, _cfg = _firewall(text, cwd)
        if directory is not None:
            note_handled(directory, shell=shell, real=real, mode="script",
                         decision="deny" if not result.allowed else "checked", text=text)
        if not result.allowed:
            _record_deny(cwd, _session_id(directory or Path(cwd), cwd), result.rule_id)
            sys.stderr.write(result.reason + "\n")
            return 2
        return _spawn(real, shell, argv, exec_)

    # mode == "guard": the form every host uses. The firewall runs here, always.
    enclosed = enclosing_guard(directory)
    result, _cfg = _firewall(payload, cwd)
    if directory is not None:
        note_handled(directory, shell=shell, real=real, mode="guard",
                     decision="deny" if not result.allowed else ("guard-enclosed" if enclosed else "guard"),
                     text=payload)
    if not result.allowed:
        _record_deny(cwd, _session_id(directory or Path(cwd), cwd), result.rule_id)
        sys.stderr.write(result.reason + "\n")
        return 2
    if enclosed:
        # An enclosing guard pass owns redaction, compaction and the retrieve handle for this output, and it already
        # recorded the call. Running the output pipeline again would elide twice and lose the inner pointer.
        return _spawn(real, shell, argv, exec_)

    from .wrapper import run_wrapped_command

    return run_wrapped_command([real, "-c", payload], session_id=_session_id(directory or Path(cwd), cwd))


# ----------------------------------------------------------------------------------------------------------------
# The launcher, and the sweep
# ----------------------------------------------------------------------------------------------------------------

def launch(cmd: Sequence[str], home: Path, nonce: Optional[str] = None, exec_: bool = True) -> int:
    """Run a host with the shim first on PATH, for this process tree only.

    Nothing is written outside `~/.hookbrake/shim/<nonce>/` and nothing outside this process tree changes, so there is
    no PATH edit on disk that a crash could leave broken.
    """
    shells = find_shells()
    if not shells:
        sys.stderr.write("hookbrake shim: no shell to shim was found on PATH (looked for "
                         + ", ".join(shell_names()) + ").\n")
        return 1
    if not cmd:
        sys.stderr.write("hookbrake shim run: nothing to run. Usage: hookbrake shim run -- <command> [args...]\n")
        return 1
    nonce = nonce or uuid.uuid4().hex[:12]
    directory = session_dir(home, nonce)
    create_session(home, nonce=nonce, shells=shells, owner_pid=os.getpid())
    env = session_env(directory)
    sys.stderr.write(f"HookBrake: involuntary mode armed for this session ({', '.join(sorted(shells))}); "
                     f"`hookbrake shim check` proves it is first on PATH.\n")
    if os.name != "nt" and exec_:
        os.execvpe(cmd[0], list(cmd), env)
        return 126  # unreachable
    try:
        return subprocess.run(list(cmd), env=env).returncode
    except OSError as exc:
        sys.stderr.write(f"hookbrake shim run: could not start {cmd[0]}: {exc.__class__.__name__}\n")
        return 126


def sessions(home: Path) -> List[Dict[str, Any]]:
    root = shim_root(home)
    out: List[Dict[str, Any]] = []
    if not root.is_dir():
        return out
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        manifest = load_manifest(entry) or {}
        try:
            pid = int((entry / OWNER).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            pid = int(manifest.get("owner_pid") or 0)
        out.append({"nonce": entry.name, "path": str(entry), "owner_pid": pid, "alive": pid_alive(pid),
                    "shells": sorted((manifest.get("shells") or {}).keys()),
                    "created": manifest.get("created", "")})
    return out


def sweep(home: Path, older_than_secs: int = 86400, now: Optional[float] = None) -> List[str]:
    """Remove session directories whose owner is gone and that are old enough to be nobody's session.

    A live pid is never swept: on a busy machine a reused pid would otherwise delete a working session's shim.
    """
    now = time.time() if now is None else now
    removed: List[str] = []
    for entry in sessions(home):
        if entry["nonce"] == INSTALLED or entry["alive"]:
            continue
        try:
            age = now - (Path(entry["path"]) / MANIFEST).stat().st_mtime
        except OSError:
            age = older_than_secs + 1
        if age < older_than_secs:
            continue
        try:
            shutil.rmtree(entry["path"])
            removed.append(entry["nonce"])
        except OSError:
            pass
    return removed
