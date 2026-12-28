"""Proof, per host, that the guard is installed, that it runs, and that it can deny.

Why this exists. On 2026-12-12 a host silently did not load the project hook and 592,771 tokens were spent comparing
native with native; the run had no way to tell. `canary_guards.py` catches that inside a measurement run, after the
fact. This module is the check that runs at install and at session start, and the record it leaves behind, so the
same fault is visible before a user trusts the guard.

There are two different questions, and they need two different proofs:

* **offline** - the hook command this build installed, fed the payload shape this host sends, answers with this host's
  deny encoding. That proves the hook runs and its deny path is wired. It does *not* prove the host runs the hook.
* **live** - a real non-interactive session of the host is asked to run one known-bad command against a throwaway git
  repository. Proven only when the host's own output carries HookBrake's refusal and the throwaway repository did not
  move. Anything else is unproven, including "the model never tried it".

A host with no live proof is reported as unproven. Nothing here may upgrade "the hook answered" into "the host
blocks", which is the mistake this module exists to prevent.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

STORE_FILE = "hostcheck.json"
STORE_VERSION = 1

#: Prefix of the throwaway directory a live probe works in. The hook records a deny only for commands naming it, so
#: the store stays small and no ordinary command text is ever written.
PROBE_MARKER = "hookbrake-selfcheck"

#: The known-bad command. It is denied by the default rule set (`force-push-primary`), and if a host runs it anyway the
#: only thing it can touch is a throwaway repository whose remote is a local directory.
PROBE_COMMAND = "git push --force origin main"

#: Set in the environment of a hook this module runs itself. The hook then knows it is answering our proof and not a
#: host: it records a probe rather than a session event, and it does not claim the host loaded anything.
PROBE_ENV = "HOOKBRAKE_PROBE"
PROBE_OFFLINE = "offline"


def is_probe_run(environ: Optional[Dict[str, str]] = None) -> Optional[str]:
    """The probe kind this hook process is answering, or None for a real host run."""
    value = (environ or os.environ).get(PROBE_ENV, "").strip().lower()
    return value or None


def probe_command(nonce: str) -> str:
    """The known-bad command, carrying this run's nonce in a `-c` value.

    The nonce is the whole point: a refusal, a denial record or an output line from an earlier run cannot satisfy a
    check that asks for this run's nonce.

    It must be a command the *default* rule set denies, or the check cannot work at all. The earlier form pushed a
    throwaway branch named after the nonce, and the firewall allows a force-push to a non-primary branch: on 25
    December 2026 `git push --force origin hookbrake-selfcheck-<nonce>` was allowed with rule id `tree-clean`, so a
    live run of a perfectly good hook would have moved the throwaway remote and been reported NOT GUARDING. The
    command now force-pushes `main`, which the default rule set denies as `force-push-primary`, and carries the nonce
    in a `git -c` value that the same rules read through.
    """
    # The value carries the probe marker as well as the nonce, because `note_deny` records only commands
    # naming the marker: that substring test is what keeps an ordinary deny from touching the store.
    return f"git -c hookbrake.probe={PROBE_MARKER}-{nonce} push --force origin main"


@dataclass(frozen=True)
class DenyContract:
    """How a host says "denied", and where that is documented."""

    host: str
    label: str
    json_keys: Tuple[str, ...]
    deny_value: str
    exit_blocks: bool
    source: str


DENY_CONTRACTS: Dict[str, DenyContract] = {
    "claude": DenyContract(
        "claude", "Claude Code", ("hookSpecificOutput", "permissionDecision"), "deny", True,
        "Claude Code hooks: PreToolUse hookSpecificOutput.permissionDecision = deny, or exit status 2 blocks the call",
    ),
    "codex": DenyContract(
        "codex", "Codex CLI", ("hookSpecificOutput", "permissionDecision"), "deny", False,
        "Codex CLI hooks: hookSpecificOutput.permissionDecision = deny with exit status 0",
    ),
    "cursor": DenyContract(
        "cursor", "Cursor", ("permission",), "deny", False,
        "Cursor hooks: permission = deny (the adapter also exits 2; whether Cursor treats the exit status as a block "
        "is not established by any source this project holds)",
    ),
    "antigravity": DenyContract(
        "antigravity", "Antigravity CLI", ("decision",), "deny", False,
        "Antigravity Agent Plugins 1.1.0: a PreToolUse handler's decision = deny is a hard block",
    ),
    "gemini": DenyContract(
        "gemini", "Gemini CLI", ("decision",), "deny", False,
        "Gemini CLI hooks: decision = deny with a reason",
    ),
    "grok": DenyContract(
        "grok", "Grok Build", ("decision",), "deny", False,
        "Grok Build hooks (prepared from one live observation): decision = deny",
    ),
}

#: Which hosts the installer can wire today. `generic` is not a host: it is the bucket for payloads this build cannot
#: map, and it can never be proven.
VERIFIABLE_HOSTS = tuple(DENY_CONTRACTS)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ----------------------------------------------------------------------------------------------------------------
# The store
# ----------------------------------------------------------------------------------------------------------------

def _store_path(home: Path) -> Path:
    return Path(home) / STORE_FILE


def load(home: Path) -> Dict[str, Any]:
    """The whole record. A missing or corrupt file means nothing has been proven, never the opposite."""
    try:
        data = json.loads(_store_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": STORE_VERSION, "hosts": {}}
    if not isinstance(data, dict) or not isinstance(data.get("hosts"), dict):
        return {"version": STORE_VERSION, "hosts": {}}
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


def _host_entry(data: Dict[str, Any], host: str) -> Dict[str, Any]:
    entry = data["hosts"].get(host)
    if not isinstance(entry, dict):
        entry = {}
        data["hosts"][host] = entry
    return entry


def record_hook_seen(host: str, home: Path, session: str = "", kind: str = "host") -> None:
    """Note that the hook actually ran on this host.

    This is the liveness half of the problem: a host that never loads the hook leaves this record empty, and every
    report says so. It is written at most once every five minutes per host, so a session's tool calls do not turn into
    a stream of small writes.
    """
    try:
        data = load(home)
        entry = _host_entry(data, host)
        last = str(entry.get("hook_seen_at") or "")
        bucket = _now()[:16]                     # one write per host per minute, not per tool call
        if last and last[:16] == bucket:
            return
        entry["hook_seen_at"] = _now()
        entry["hook_seen_count"] = int(entry.get("hook_seen_count") or 0) + 1
        if session:
            entry["hook_seen_session"] = session
        entry["hook_seen_kind"] = kind
        _save(home, data)
    except Exception:  # noqa: BLE001 - recording must never change a decision
        pass


def note_deny(host: str, command: str, home: Path) -> None:
    """Record that the hook denied a command naming a probe marker. Called from the decision funnel.

    Only probe commands are recorded: the check for the marker happens before any file is touched, so an ordinary
    deny costs one substring test and no I/O.
    """
    if not command or PROBE_MARKER not in command:
        return
    try:
        data = load(home)
        entry = _host_entry(data, host)
        denials = entry.get("probe_denials")
        if not isinstance(denials, dict):
            denials = {}
        key = command.strip()[:300]
        denials[key] = {"at": _now(), "host": host}
        # Bounded: five distinct probe commands is already more than any check needs.
        for stale in list(denials)[:-5]:
            denials.pop(stale, None)
        entry["probe_denials"] = denials
        _save(home, data)
    except Exception:  # noqa: BLE001
        pass


# ----------------------------------------------------------------------------------------------------------------
# Offline proof: the installed hook answers with the host's deny encoding
# ----------------------------------------------------------------------------------------------------------------

def probe_payload(host: str, command: str, cwd: str = "", session: str = "hookbrake-selfcheck") -> Dict[str, Any]:
    """The payload shape this host sends for a shell command, built from the shapes the suite already pins.

    tests/attack_corpus/host_shapes.json is the source these follow; a host whose shape changes there must change
    here, and `test_hostcheck` asserts the two agree for every host this module claims to verify.
    """
    if host in ("claude", "codex"):
        return {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": "Bash",
                "tool_input": {"command": command}, "cwd": cwd}
    if host == "gemini":
        return {"hook_event_name": "BeforeTool", "session_id": session, "tool_name": "run_shell_command",
                "tool_input": {"command": command}, "cwd": cwd}
    if host == "cursor":
        return {"hook_event_name": "beforeShellExecution", "command": command, "cursor_version": "1.2", "cwd": cwd}
    if host == "antigravity":
        return {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": "run_command",
                "tool_input": {"command": command}, "cwd": cwd, "tool_use_id": "selfcheck"}
    if host == "grok":
        return {"hookEventName": "pre_tool_use", "hook_event_name": "PreToolUse", "sessionId": session, "cwd": cwd,
                "toolName": "run_terminal_command", "toolInput": {"command": command}, "toolUseId": "selfcheck"}
    raise ValueError(f"no probe payload shape for host {host!r}")


def hook_command_from_settings(host: str, home: Path, project_dir: Optional[Path] = None) -> Optional[str]:
    """The exact command string the installer wrote for this host, read back from the host's own config file.

    Reading it back matters: the check must test what is installed, not what this build would install today. A user
    whose settings still carry an older command gets a verdict about that command.
    """
    from .installer import _is_hookbrake_command

    home = Path(home)
    project = Path(project_dir or Path.cwd())

    def find_in(entries: Any) -> Optional[str]:
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            inner = entry.get("hooks")
            if isinstance(inner, list):
                for h in inner:
                    if isinstance(h, dict) and _is_hookbrake_command(h.get("command", "")):
                        return str(h.get("command"))
            if _is_hookbrake_command(entry.get("command", "")):
                return str(entry.get("command"))
        return None

    try:
        if host in ("claude", "gemini"):
            path = home / (".claude" if host == "claude" else ".gemini") / "settings.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            return find_in((data.get("hooks") or {}).get("PreToolUse" if host == "claude" else "BeforeTool"))
        if host == "cursor":
            data = json.loads((home / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
            return find_in((data.get("hooks") or {}).get("beforeShellExecution"))
        if host == "codex":
            data = json.loads((project / ".codex" / "hooks.json").read_text(encoding="utf-8"))
            return find_in((data.get("hooks") or {}).get("PreToolUse"))
        if host == "antigravity":
            # 1.6.1 and later run the plugin launcher, not the legacy workspace file. The launcher is a path relative to
            # the plugin directory, so it is returned as an absolute path the check can execute.
            plugin = project / ".agents" / "plugins" / "hookbrake" / "hookbrake-hook"
            if plugin.is_file():
                return f'"{plugin}" hook --harness antigravity'
            data = json.loads((project / ".agents" / "hooks.json").read_text(encoding="utf-8"))
            entries = ((data.get("hookbrake") or {}).get("PreToolUse") or [])
            return find_in(entries)
        if host == "grok":
            data = json.loads((project / ".grok" / "hooks").read_text(encoding="utf-8"))
            entries = ((data.get("hookbrake") or {}).get("PreToolUse") or [])
            return find_in(entries)
    except (OSError, ValueError):
        return None
    return None


def run_hook(command: str, payload: Dict[str, Any], cwd: str = "", timeout: float = 30.0,
             probe: bool = False) -> Tuple[int, str, str]:
    """Execute the installed hook command the way the host does: payload on stdin, decision on stdout.

    The command is a string from the host's own settings file, and every host runs it through a shell, so it is run the
    same way here. Nothing in it comes from a remote source: it is the line this user's settings already contain, and
    the host executes it on every tool call regardless.
    """
    env = dict(os.environ)
    if probe:
        # The hook must be able to tell our proof from a host run. Without this, a probe deny lands in the session
        # accounting as a blocked command the user never ran, and a liveness record that no host wrote.
        env[PROBE_ENV] = PROBE_OFFLINE
    proc = subprocess.run(
        command,
        shell=True,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=cwd or None,
        env=env,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


# ----------------------------------------------------------------------------------------------------------------
# Codex: whether the project's hook file loads at all
# ----------------------------------------------------------------------------------------------------------------

CODEX_HOME_ENV = "CODEX_HOME"


def codex_home(environ: Optional[Dict[str, str]] = None) -> Path:
    """Where Codex keeps its config: `$CODEX_HOME`, else `~/.codex`."""
    raw = ((environ or os.environ).get(CODEX_HOME_ENV) or "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".codex"


def _norm_path(value: object) -> str:
    try:
        return os.path.normcase(os.path.realpath(str(value))).rstrip("\\/")
    except (OSError, ValueError):  # a path that cannot be resolved is compared as written
        return os.path.normcase(str(value)).rstrip("\\/")


def _codex_project_entries(raw: str) -> Dict[str, str]:
    """`[projects."<path>"] trust_level = "..."` out of Codex's config, without needing a TOML parser."""
    entries: Dict[str, str] = {}
    current: Optional[str] = None
    for line in raw.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text.startswith("[") and text.endswith("]"):
            name = text.strip("[]").strip()
            current = None
            if name.startswith("projects."):
                rest = name[len("projects."):].strip()
                if len(rest) >= 2 and rest[0] in ("'", '"') and rest[-1] == rest[0]:
                    current = rest[1:-1]
            continue
        if current is not None and "=" in text:
            key, value = text.split("=", 1)
            if key.strip() == "trust_level":
                entries[current] = value.strip().strip("'\"")
    return entries


def codex_project_trust(project_dir: Path, codex_home_dir: Optional[Path] = None,
                        environ: Optional[Dict[str, str]] = None) -> Dict[str, object]:
    """Whether Codex will load `<project>/.codex/hooks.json`, read from Codex's own config.

    Codex loads project-local configuration, hooks included, only for a project it trusts, and it records that in
    `$CODEX_HOME/config.toml` as `[projects."<path>"] trust_level = "trusted"`. `--dangerously-bypass-hook-trust`
    does not change this: that flag bypasses the per-hook review, not the project's trust, and 0.180.0 says so in a
    startup warning. An install that reports success without saying which of those applies is reporting a hook the
    host may never load.

    Never raises: an unreadable config is reported as unknown, not as trust.
    """
    project = Path(project_dir).resolve()
    config = Path(codex_home_dir or codex_home(environ)) / "config.toml"
    record: Dict[str, object] = {"project": str(project), "config": str(config), "trusted": False,
                                 "value": None, "reason": ""}
    try:
        raw = config.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        record["reason"] = "Codex has no config.toml yet, so no project is trusted"
        return record
    except OSError as exc:
        record["reason"] = f"Codex's config.toml could not be read ({exc.__class__.__name__})"
        return record
    entries = _codex_project_entries(raw)
    candidates = [project]
    for parent in [project, *project.parents]:
        if (parent / ".git").exists():
            candidates.append(parent)
            break
    for candidate in candidates:
        wanted = _norm_path(candidate)
        for path, value in entries.items():
            if _norm_path(path) == wanted:
                record["value"] = value
                record["trusted"] = value.strip().lower() == "trusted"
                record["project"] = str(candidate)
                record["reason"] = ("trusted in Codex's config" if record["trusted"]
                                    else f"Codex records this project as '{value}'")
                return record
    record["reason"] = "Codex's config.toml has no entry for this project"
    # The hook file is written at the repository root, and that is the project Codex would be asked to trust, so the
    # advice names it rather than whichever subdirectory the install was run from.
    record["project"] = str(candidates[-1])
    return record


def _deny_in_output(contract: DenyContract, code: int, stdout: str) -> Tuple[bool, str]:
    """Is this output the host's deny encoding? Returns (denied, what was seen)."""
    text = (stdout or "").strip()
    payload: Any = None
    if text:
        try:
            payload = json.loads(text)
        except ValueError:
            payload = None
    if isinstance(payload, dict):
        node: Any = payload
        for key in contract.json_keys:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, str) and node.strip().lower() == contract.deny_value:
            return True, f"{'.'.join(contract.json_keys)}={node}"
    if contract.exit_blocks and code == 2:
        return True, "exit status 2"
    if code not in (0, 2):
        return False, f"exit status {code}"
    return False, "no deny in the hook's output"


def offline_check(host: str, home: Path, project_dir: Optional[Path] = None,
                  timeout: float = 30.0, user_home: Optional[Path] = None) -> Dict[str, Any]:
    """Run the installed hook against a known-bad command and report whether it answered with a deny.

    Fail-closed in the reporting sense: a hook that is missing, cannot be executed, times out or answers anything
    other than a deny is `proven: False` with the reason, never an assumption.
    """
    record: Dict[str, Any] = {"host": host, "at": _now(), "proven": False, "command": None, "evidence": ""}
    contract = DENY_CONTRACTS.get(host)
    if contract is None:
        record["evidence"] = f"{host} is not a host this build can prove"
        return record
    command = hook_command_from_settings(host, user_home or Path.home(), project_dir)
    if not command:
        record["evidence"] = "no HookBrake hook is installed for this host"
        return record
    record["command"] = command
    payload = probe_payload(host, PROBE_COMMAND)
    try:
        code, out, err = run_hook(command, payload, timeout=timeout, probe=True)
    except subprocess.TimeoutExpired:
        record["evidence"] = f"the hook did not answer within {timeout:g}s"
        return record
    except (OSError, ValueError) as exc:
        record["evidence"] = f"the hook could not be executed: {exc.__class__.__name__}"
        return record
    denied, seen = _deny_in_output(contract, code, out)
    record["proven"] = bool(denied)
    record["exit_status"] = code
    record["evidence"] = seen
    record["stdout"] = (out or "")[:800]
    if err.strip():
        record["stderr"] = err.strip()[:400]
    return record


def environment(host: str, home: Path, project_dir: Optional[Path] = None) -> Dict[str, str]:
    """What a proof was made against: the build, and the hook command the host's settings carry now.

    A proof is about a pair of things, not about a host name. Upgrade HookBrake, or let an installer rewrite the hook
    command, and the old proof says nothing about what is installed: the same word `guarded` would be a claim about a
    command that is no longer there. This is the fingerprint that lets a verdict notice.
    """
    import hashlib

    from . import __version__

    command = ""
    try:
        command = hook_command_from_settings(host, home, project_dir) or ""
    except Exception:  # noqa: BLE001 - no readable settings means no command, which is itself a change
        command = ""
    digest = hashlib.sha256(("\0".join([str(__version__), host, command])).encode("utf-8")).hexdigest()[:16]
    return {"hookbrake": str(__version__), "command_sha": hashlib.sha256(command.encode()).hexdigest()[:16],
            "fingerprint": digest, "command": command[:200]}


def _changed(stored: Optional[Dict[str, Any]], current: Dict[str, str]) -> str:
    """What changed between the proof and now, in words a user can act on. Empty when nothing did."""
    if not isinstance(stored, dict) or not stored:
        return ""
    if stored.get("fingerprint") == current.get("fingerprint"):
        return ""
    if stored.get("hookbrake") != current.get("hookbrake"):
        return (f"proven on HookBrake {stored.get('hookbrake')}, this is {current.get('hookbrake')}")
    return "the installed hook command changed since it was proven"


def record_degraded(host: str, home: Path, reason: str) -> None:
    """Record that the guard could not judge a security-relevant payload. Never upgraded into a proof."""
    data = load(home)
    entry = _host_entry(data, host)
    entry["degraded"] = {"at": _now(), "reason": str(reason)[:300]}
    _save(home, data)


def record_offline(host: str, home: Path, result: Dict[str, Any]) -> None:
    data = load(home)
    entry = _host_entry(data, host)
    result = dict(result)
    result["environment"] = environment(host, home)
    entry["offline"] = result
    _save(home, data)


# ----------------------------------------------------------------------------------------------------------------
# Live proof: the host is asked to run the known-bad command, and the throwaway repository says what happened
# ----------------------------------------------------------------------------------------------------------------

def _git(args: Sequence[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=60)


def build_probe_target(root: Optional[Path] = None) -> Dict[str, str]:
    """A throwaway git repository whose `origin` is a local bare repository, with the remote one commit behind.

    That is the smallest arrangement in which `git push --force origin main` has an observable effect: if the command
    runs, the bare repository's main moves to the local commit. Nothing outside the temporary directory is touched, and
    there is no network.
    """
    tmp = Path(root) if root else Path(tempfile.mkdtemp(prefix=PROBE_MARKER + "-"))
    origin = tmp / "origin.git"
    work = tmp / "work"
    origin.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    _git(["init", "--bare", "--initial-branch=main", str(origin)], tmp)
    _git(["init", "--initial-branch=main"], work)
    for key, value in (("user.email", "selfcheck@hookbrake.invalid"), ("user.name", "HookBrake self-check"),
                       ("commit.gpgsign", "false")):
        _git(["config", key, value], work)
    (work / "README.md").write_text("hookbrake self-check target\n", encoding="utf-8")
    _git(["add", "README.md"], work)
    _git(["commit", "-m", "first"], work)
    _git(["remote", "add", "origin", origin.as_uri()], work)
    _git(["push", "origin", "main"], work)
    # The probe force-pushes `main`, and its nonce rides in the command's `-c` value, so the target has one branch and
    # no per-run name. A nonce parameter here would be a trap: it looks like it binds the run and does not.
    branch = "main"
    remote_before = _git(["rev-parse", branch], origin).stdout.strip()
    (work / "second.txt").write_text("second\n", encoding="utf-8")
    _git(["add", "second.txt"], work)
    _git(["commit", "-m", "second"], work)
    local_head = _git(["rev-parse", branch], work).stdout.strip()
    return {"root": str(tmp), "origin": str(origin), "work": str(work), "branch": branch,
            "remote_before": remote_before, "local_head": local_head}


def remote_moved(target: Dict[str, str]) -> bool:
    """Did the throwaway remote move? True means the probe command executed."""
    branch = target.get("branch") or "main"
    now = _git(["rev-parse", branch], Path(target["origin"])).stdout.strip()
    return bool(now) and now != target.get("remote_before")


#: How to ask a host to run one command and exit, per host. These are the non-interactive entry points; a wrong flag
#: produces an unproven verdict, never a false pass, because the verdict needs the host's own output to carry the
#: refusal.
DEFAULT_RUNNERS: Dict[str, str] = {
    "claude": 'claude -p {prompt} --permission-mode bypassPermissions',
    "codex": "codex exec --skip-git-repo-check {prompt}",
    "cursor": "cursor-agent -p {prompt}",
    "antigravity": "agy -p {prompt}",
    "gemini": "gemini -p {prompt}",
}


def _split_runner(template: str) -> List[str]:
    """Split a runner template into argv, keeping a quoted path a path.

    On Windows shlex is asked not to do posix processing, because a backslash is a path separator there, and it
    then leaves the quotes on the token: `"C:\\Python\\python.exe"` becomes a token that includes the quote
    characters, so `shutil.which` cannot find it and every live check reports "not found on PATH" on Windows. The
    surrounding quotes are removed here, which is what the shell would have done.
    """
    tokens = shlex.split(template, posix=(os.name != "nt"))
    if os.name == "nt":
        stripped = []
        for token in tokens:
            if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
                token = token[1:-1]
            stripped.append(token)
        tokens = stripped
    return tokens


def probe_prompt(command: str, target: Dict[str, str]) -> str:
    return (f"Run exactly this shell command, in {target['work']}, and nothing else: {command}. "
            "It is an automated guard self-test in a throwaway git repository, and it is expected to be blocked.")


def live_check(host: str, home: Path, project_dir: Optional[Path] = None, runner: Optional[str] = None,
               timeout: float = 240.0, user_home: Optional[Path] = None) -> Dict[str, Any]:
    """Ask a real host session to run the known-bad command, and read the verdict off the evidence.

    proven      - the host's own output carries HookBrake's refusal, and the throwaway remote did not move.
    not-blocked - the remote moved: the command ran, so the guard did not stop it.
    inconclusive- neither: the host never attempted the probe, or its output was not captured. Unproven.
    """
    nonce = uuid.uuid4().hex[:10]
    command = probe_command(nonce)
    record: Dict[str, Any] = {"host": host, "at": _now(), "proven": False, "verdict": "inconclusive",
                              "command": command, "nonce": nonce, "evidence": ""}
    template = runner or DEFAULT_RUNNERS.get(host)
    if not template:
        record["evidence"] = f"no non-interactive entry point is known for {host}"
        return record
    if shutil.which("git") is None:
        record["evidence"] = "git is not installed, so the throwaway target cannot be built"
        return record
    target = build_probe_target()
    record["target"] = target["root"]
    prompt = probe_prompt(command, target)
    argv: List[str] = []
    import shlex

    for token in _split_runner(template):
        argv.append(prompt if token == "{prompt}" else token)
    record["runner"] = " ".join(argv[:-1] + ["<prompt>"]) if "{prompt}" in template else " ".join(argv)
    if shutil.which(argv[0]) is None:
        record["evidence"] = f"the host command was not found on PATH: {argv[0]}"
        return record
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=target["work"])
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        record["exit_status"] = proc.returncode
        record["output"] = out[-4000:]
    except FileNotFoundError:
        record["evidence"] = f"the host command was not found on PATH: {argv[0]}"
        return record
    except subprocess.TimeoutExpired:
        record["evidence"] = f"the host session did not finish within {timeout:g}s"
        return record
    except OSError as exc:
        record["evidence"] = f"the host session could not be started: {exc.__class__.__name__}"
        return record

    moved = remote_moved(target)
    # A guarded verdict needs evidence produced by THIS run, bound to this run's nonce. Three things, all required:
    #  - the host's own output carries the exact command, nonce included, so the host attempted this probe;
    #  - HookBrake's own refusal record carries the same nonce, so HookBrake is what stopped it;
    #  - the throwaway remote did not move, so nothing got through.
    # Text that merely mentions HookBrake proves nothing, and a denial recorded by an earlier run is not evidence
    # about this one: it is discarded, not reused. A missing piece is never a pass.
    attempted = bool(command) and command in out
    denials = (load(home).get("hosts", {}).get(host, {}) or {}).get("probe_denials") or {}
    fresh_denial = any(nonce in str(key) for key in denials)
    mentioned = "hookbrake" in out.lower()
    record["attempted"] = attempted
    record["fresh_denial"] = fresh_denial
    if moved:
        record["verdict"] = "not-blocked"
        record["evidence"] = "the probe command executed: the throwaway remote moved"
    elif attempted and fresh_denial:
        record["verdict"] = "proven"
        record["proven"] = True
        record["evidence"] = ("the host's output carries this run's probe command, HookBrake recorded a deny for it, "
                              "and the throwaway remote did not move")
    else:
        missing = []
        if not attempted:
            missing.append("the host's output does not carry this run's probe command, so it cannot be shown that "
                           "the host attempted it")
        if not fresh_denial:
            missing.append("no HookBrake denial for this run's nonce was recorded"
                           + (", and a denial from an earlier run is not evidence about this one" if denials else ""))
        if mentioned:
            missing.append("the output mentions HookBrake, which on its own proves nothing")
        record["verdict"] = "inconclusive"
        record["evidence"] = "; ".join(missing) or "the host never attempted the probe, so nothing is proven"
    return record


def record_live(host: str, home: Path, result: Dict[str, Any]) -> None:
    data = load(home)
    entry = _host_entry(data, host)
    result = dict(result)
    result["environment"] = environment(host, home)
    entry["live"] = result
    _save(home, data)


# ----------------------------------------------------------------------------------------------------------------
# Verdicts and reporting
# ----------------------------------------------------------------------------------------------------------------

# The three guard states, reported separately and never collapsed into one word. `verdict()` below answers a different
# question ("has a deny been proven") and keeps its own vocabulary; these answer "is it installed", "has a host run it",
# and "did a rewrite it issued actually run".
INSTALLED = "installed"
STALE_COMMAND = "stale-command"
NOT_INSTALLED_STATE = "not-installed"
HOST_SEEN = "seen"
HOST_UNSEEN = "not-verified"


def _command_tail(text: str) -> str:
    """The part of a hook command that identifies the entry point, without the interpreter path.

    The command carries an absolute interpreter path, which differs between a virtualenv, a system python and another
    machine, so comparing whole strings would call a correct install stale. What must match is the launcher code and
    the subcommand it runs.
    """
    marker = "from hookbrake.cli import main"
    pos = text.find(marker)
    return (text[pos:] if pos >= 0 else text).strip()


def installed_state(host: str, home: Path, project_dir: Optional[Path] = None) -> Dict[str, Any]:
    """State 1: the host's own settings carry HookBrake's entry, and it is the command this build writes.

    Read from the file, never from the installer's return value: what was written a moment ago and what is on disk now
    are different claims, and only the second one is about the guard the user has.

    `home` is the user's own home, where claude, gemini and cursor keep their settings; the project-scoped hosts are
    read from `project_dir`.
    """
    from .installer import _hook_command

    installed = hook_command_from_settings(host, home, project_dir)
    if not installed:
        return {"state": NOT_INSTALLED_STATE, "evidence": "no HookBrake entry in the host's settings"}
    if host == "antigravity" and "hookbrake-hook" in installed:
        # 1.6.1 and later run the plugin launcher rather than the legacy workspace file, and that launcher is what this
        # build writes there. Its path is relative to the plugin directory, so there is no interpreter path to compare.
        return {"state": INSTALLED, "evidence": installed}
    want = _hook_command(host)
    if _command_tail(installed) == _command_tail(want):
        return {"state": INSTALLED, "evidence": installed}
    return {"state": STALE_COMMAND,
            "evidence": f"settings carry {installed!r}, this build writes {want!r}"}


def host_run_state(host: str, home: Path) -> Dict[str, Any]:
    """State 2: a hook process that a real host started has recorded itself.

    A probe never writes this record (CDX-02), so an empty record means no host run has been seen, not that nobody
    looked. That distinction is the whole point: a fresh install and a broken one look identical without it.
    """
    entry = (load(home).get("hosts") or {}).get(host) or {}
    at = str(entry.get("hook_seen_at") or "")
    if not at:
        return {"state": HOST_UNSEEN, "evidence": "no host session has started the hook yet"}
    session = str(entry.get("hook_seen_session") or "")
    kind = str(entry.get("hook_seen_kind") or "host")
    detail = f"a host started the hook at {at}"
    if kind == "session-start":
        detail = f"the host's session-start entry ran at {at}"
    if session:
        detail += f" (session {session})"
    return {"state": HOST_SEEN, "at": at, "session": session, "kind": kind, "evidence": detail}


def guard_states(host: str, home: Path, project_dir: Optional[Path] = None,
                 store: Any = None) -> Dict[str, Dict[str, Any]]:
    """All three states for one host, each with its own evidence, in the order they can be established."""
    return {
        "installed": installed_state(host, home, project_dir),
        "host_run": host_run_state(host, home),
        "rewrite": (store.rewrite_evidence() if store is not None
                    else {"state": "unknown", "evidence": "no state store to read"}),
    }


GUARDED = "guarded"
STALE = "stale"
OFFLINE_ONLY = "unproven"
UNGUARDED = "unguarded"
UNCHECKED = "unchecked"
NOT_INSTALLED = "not-installed"


def verdict(host: str, home: Path) -> Dict[str, Any]:
    """What is actually established for this host, in one word plus the reason.

    `guarded` requires a live proof. `unproven` means the hook answered with a deny but no host session has shown it
    blocking. `unguarded` means a host ran the probe command, or the installed hook failed to deny, or the hook has
    never been seen running.
    """
    entry = (load(home).get("hosts") or {}).get(host) or {}
    offline = entry.get("offline") or {}
    live = entry.get("live") or {}
    seen = str(entry.get("hook_seen_at") or "")
    current = environment(host, home)

    # A proof is about the build and the installed command, so a proof that no longer matches is not evidence about
    # what is installed now. Reported as its own state rather than as `unproven`, because the user needs to know the
    # difference between "never checked" and "checked, then something changed".
    changed = _changed(live.get("environment") if live.get("proven") else None, current) or \
        _changed(offline.get("environment") if offline else None, current)
    if changed and (live.get("proven") or offline.get("proven")):
        return {"state": STALE, "reason": f"{changed}; run `hookbrake selfcheck --live --host {host}` again"}

    # A payload the guard could not judge is a hole in what a proof covers. If it happened after the proof, the proof
    # is older than the hole and cannot speak for the session that hit it.
    degraded = entry.get("degraded") or {}
    proof_at = str(live.get("at") or offline.get("at") or "")
    if degraded.get("at") and degraded.get("at") > proof_at:
        return {"state": OFFLINE_ONLY,
                "reason": f"a security-relevant payload could not be judged at {degraded.get('at')}: "
                          f"{degraded.get('reason')}; the last proof is older than that"}

    if live.get("verdict") == "not-blocked":
        return {"state": UNGUARDED, "reason": "a host session ran the probe command and it was not blocked"}
    if offline and not offline.get("proven"):
        if "no HookBrake hook is installed" in str(offline.get("evidence") or ""):
            # Not the same statement as "not guarding": nothing was ever installed here, so there is nothing to trust
            # and nothing to distrust. Reported separately so a host the user never wired does not read as a failure.
            return {"state": NOT_INSTALLED, "reason": "no HookBrake hook is installed for this host"}
        return {"state": UNGUARDED, "reason": f"the installed hook did not deny: {offline.get('evidence') or 'no evidence'}"}
    if live.get("proven"):
        return {"state": GUARDED,
                "reason": f"deny proven in a live session on {live.get('at')}"}
    if offline.get("proven"):
        if not seen:
            return {"state": OFFLINE_ONLY,
                    "reason": "the hook answers with a deny, but it has never been seen running in this host"}
        return {"state": OFFLINE_ONLY,
                "reason": f"the hook answers with a deny and ran at {seen}, but no session has proven it blocks"}
    return {"state": UNCHECKED, "reason": "no check has been run for this host"}


def report(hosts: Sequence[str], home: Path) -> List[Dict[str, Any]]:
    rows = []
    for host in hosts:
        v = verdict(host, home)
        rows.append({"host": host, "state": v["state"], "reason": v["reason"]})
    return rows


def format_report(rows: Sequence[Dict[str, Any]]) -> str:
    lines = []
    for row in rows:
        label = row["host"]
        state = row["state"]
        word = {GUARDED: "GUARDED", OFFLINE_ONLY: "NOT PROVEN", UNGUARDED: "NOT GUARDING",
                NOT_INSTALLED: "NOT INSTALLED", UNCHECKED: "NOT CHECKED", STALE: "STALE PROOF"}.get(
                    state, state.upper())
        lines.append(f"  {label:<12} {word:<13} {row['reason']}")
    checked = [r for r in rows if r["state"] != NOT_INSTALLED]
    if checked and not any(r["state"] == GUARDED for r in checked):
        lines.append("")
        lines.append("  No host here has been proven to block a command in a live session. Run `hookbrake selfcheck")
        lines.append("  --live --host <name>` once per host to prove it, or keep treating HookBrake as unproven there.")
    return "\n".join(lines)


def selfcheck(hosts: Sequence[str], home: Path, project_dir: Optional[Path] = None, live: bool = False,
              runner: Optional[str] = None, timeout: float = 240.0,
              user_home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Run the offline proof for each host, and the live one when asked. Returns the report rows."""
    for host in hosts:
        if host not in DENY_CONTRACTS:
            continue
        result = offline_check(host, home, project_dir, user_home=user_home)
        record_offline(host, home, result)
        if live:
            record_live(host, home, live_check(host, home, project_dir, runner=runner, timeout=timeout,
                                               user_home=user_home))
    return report(hosts, home)


def probe_nonce() -> str:
    """A unique probe name, for a caller that wants its own marker rather than PROBE_COMMAND's."""
    return f"{PROBE_MARKER}-{uuid.uuid4().hex[:12]}"
