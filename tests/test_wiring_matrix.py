"""The wiring, per host, through the real entry point: four contracts each, in a child process.

Why this file exists. The suite at 0.5.8.dev0 had 4987 items and only 34 of them, outside the attack corpus, drove the
hook the way a host does: a process, a JSON envelope on stdin, and whatever the process writes on stdout. Everything
else called a function. That is the shape of tree where the antigravity defect shipped - every function correct, the
wiring between them wrong - because a wrong adapter field, a wrong exit code or a warning printed to stdout instead of
JSON is invisible to a test that calls `format_hook_decision` directly.

So each row here starts the process and then asks the question the host asks: exit status, is stdout one JSON object,
and does this host read that object as the decision the adapter meant. The readers are the vendor rules already
written down in tests/test_hook_wire_contract.py, loaded from that file rather than copied, so there is one place in the
tree that says what each host accepts.

The four contracts:

  allow    a benign command: the host must not read a block, and stdout must be something the host can parse.
  deny     `rm -rf /`: the host must read a block, by the route that host documents (exit 2 with a reason, or a JSON
           decision on stdout).
  rewrite  a post-tool result past the compaction floor: the host that has a replacement channel gets a replacement
           in that channel; the host that has none must do nothing at all, and must not record a saving it did not
           make. That last half is the 0.5.5 defect, and it is asserted from the state the hook wrote, not from the
           process's return value.
  post     a short post-tool result with nothing to compact: exit 0, no replacement, no crash.

Nothing here imports a decision helper to decide what to expect. The expected channel and the expected exit route are
literals per host, written from the published contract, so a wrong mapping fails this file instead of agreeing with it.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# The vendor readers, from the one file that states them.
_spec = importlib.util.spec_from_file_location("_hb_wire_contract", ROOT / "tests" / "test_hook_wire_contract.py")
_wire = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_wire)
READERS = dict(_wire.READERS)


def _reads_grok(code, out, err):
    """Grok Build's documented PreToolUse deny route, from its own user guide.

    Source: xai-org/grok-build, crates/codegen/xai-grok-pager/docs/user-guide/10-hooks.md. For `PreToolUse` the hook
    writes JSON on stdout - `{"decision": "deny", "reason": ...}`, or the same decision as
    `hookSpecificOutput.permissionDecision` with `permissionDecisionReason` - and exit 2 is an explicit deny whose
    stderr is the reason when the JSON carries none. "For PreToolUse, a deny decision in stdout JSON is honored
    regardless of exit code." `beforeShellExecution` maps to `PreToolUse`.

    This used to accept any of the three Cursor-family routes, which made the test agree with whatever the adapter
    emitted. It now reads the documented route, and the payload the adapter is fed for this host is the one the docs
    show (`toolName`/`toolInput`), not Cursor's top-level `command`.
    """
    payload = {}
    if out.strip():
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            return False
    decision = payload.get("decision")
    hook_out = payload.get("hookSpecificOutput") or {}
    decision = hook_out.get("permissionDecision") or decision
    if decision == "deny":
        return True
    return code == 2 and bool(err.strip())


READERS["grok"] = _reads_grok

HOSTS = ("claude", "codex", "gemini", "cursor", "grok", "antigravity", "generic")

# Which hosts have a post-tool replacement channel for an optimization, and which field carries it. Written from each
# vendor's published contract, not from adapters.replacement_channel: Claude and Grok Build take
# hookSpecificOutput.updatedToolOutput; Cursor and the generic third-party runner take modified_output; Codex and
# Antigravity have no post-tool replacement at all; Gemini's only replacement route is `decision: deny`, which marks the
# call failed, so it is a security action and never a compaction.
REPLACEMENT_FIELD = {
    "claude": ("hookSpecificOutput", "updatedToolOutput"),
    "grok": ("hookSpecificOutput", "updatedToolOutput"),
    "cursor": ("modified_output",),
    "generic": ("modified_output",),
    "codex": None,
    "antigravity": None,
    "gemini": None,
}

# The exit status each host documents for a block.
DENY_EXIT = {"claude": 2, "gemini": 2, "cursor": 2, "grok": 2, "generic": 2, "codex": 0, "antigravity": 0}


def _big_log() -> str:
    """A failing pytest log well past the compaction floor, so the rewrite is a real decision rather than a no-op."""
    lines = ["============================= test session starts ============================="]
    for i in range(400):
        lines += [
            f"tests/test_mod.py::test_case_{i} ____",
            f"    def test_case_{i}():",
            f"E   assert {i} == {i + 1}",
            f"tests/test_mod.py:{100 + i}: AssertionError",
        ]
    lines.append("=========================== short test summary info ===========================")
    lines += [f"FAILED tests/test_mod.py::test_case_{i} - AssertionError: assert {i} == {i + 1}" for i in range(400)]
    lines.append("400 failed in 12.34s")
    return "\n".join(lines) + "\n"


# --- the envelope each host actually sends, per phase ---------------------------------------------------------
# Taken from tests/attack_corpus/host_shapes.json, which is checked against each vendor's documented payload shape.

def _pre(host: str, command: str) -> dict:
    if host in ("claude", "codex"):
        return {"hook_event_name": "PreToolUse", "session_id": "wire-1", "tool_name": "Bash",
                "tool_input": {"command": command}, "cwd": "."}
    if host == "gemini":
        return {"hook_event_name": "BeforeTool", "tool_name": "run_shell_command",
                "tool_input": {"command": command}, "cwd": "."}
    if host == "cursor":
        return {"hook_event_name": "beforeShellExecution", "command": command, "cursor_version": "1.2", "cwd": "."}
    if host == "grok":
        # Grok Build's own PreToolUse payload, from its user guide: camelCase toolName/toolInput, no top-level command.
        return {"hookEventName": "pre_tool_use", "hook_event_name": "PreToolUse", "sessionId": "wire-1", "cwd": ".",
                "workspaceRoot": ".", "permissionMode": "default", "toolName": "run_terminal_command",
                "toolInput": {"command": command}, "timestamp": "2026-04-14T12:00:00Z", "toolUseId": "t1",
                "toolInputTruncated": False}
    if host == "antigravity":
        # Agent Plugins 1.1.0: the command is in tool_input. This is the shape 0.5.5 denied on every call.
        return {"hook_event_name": "PreToolUse", "session_id": "wire-1", "tool_name": "run_command",
                "tool_input": {"command": command}, "cwd": ".", "tool_use_id": "t1"}
    return {"command": command, "cwd": "."}


def _post(host: str, body: str) -> dict:
    base = {"session_id": "wire-1", "tool_name": "Bash", "tool_input": {"command": "pytest -q"},
            "tool_response": {"stdout": body, "exitCode": 1}, "cwd": "."}
    if host == "claude":
        base["hook_event_name"] = "PostToolUse"
    elif host == "gemini":
        base["hook_event_name"] = "AfterTool"
    elif host == "cursor":
        base.update(hook_event_name="afterShellExecution", cursor_version="2026.12.10-bbb5732")
    elif host == "grok":
        base["hook_event_name"] = "afterShellExecution"
    elif host == "antigravity":
        base.pop("tool_name")
        base["toolCall"] = {"name": "run_command", "args": {"CommandLine": "pytest -q"}}
    elif host == "generic":
        base["hook_event_name"] = "PostToolUse"
    return base


# --- the process ------------------------------------------------------------------------------------------------

def _home(tmp_path: Path, host: str) -> Path:
    home = tmp_path / f"home-{host}"
    home.mkdir(parents=True, exist_ok=True)
    (home / "art").mkdir(exist_ok=True)
    (home / "config.toml").write_text(
        "compact_threshold_chars = 500\n"
        "digest_min_chars = 0\n"
        f"artifacts_dir = {json.dumps(str(home / 'art'))}\n",
        encoding="utf-8",
    )
    return home


def _env(home: Path, host: str) -> dict:
    env = {**os.environ}
    for key in ("HOME", "USERPROFILE"):
        env[key] = str(home)
    env["HOOKBRAKE_HOME"] = str(home)
    env["HOOKBRAKE_DISABLE"] = ""
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    if host == "grok":
        env["HOOKBRAKE_GROK_EXPERIMENTAL"] = "1"  # the adapter is prepared, not verified, and off until opted in
    else:
        env.pop("HOOKBRAKE_GROK_EXPERIMENTAL", None)
    return env


def _hook(home: Path, host: str, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", "hook", "--harness", host],
        input=json.dumps(payload), capture_output=True, text=True, env=_env(home, host),
        cwd=str(home), timeout=180,
    )


def _one_json_object(proc: subprocess.CompletedProcess, what: str) -> dict:
    """A host parses stdout as one JSON object. Empty is allowed; two objects, or log text, is a broken wire."""
    out = proc.stdout
    if not out.strip():
        return {}
    try:
        payload = json.loads(out)
    except json.JSONDecodeError as exc:  # pragma: no cover - the failure message is the point
        raise AssertionError(f"{what}: stdout is not one JSON object ({exc}); stdout={out[:400]!r} "
                             f"stderr={proc.stderr[:200]!r}") from None
    assert isinstance(payload, dict), f"{what}: stdout parsed to {type(payload).__name__}, not an object"
    return payload


def _savings_claimed(home: Path) -> list:
    """What the hook recorded as characters it saved. A host with no replacement channel must record none."""
    db = home / "state.db"
    if not db.exists():
        return []
    with sqlite3.connect(db) as conn:
        try:
            rows = conn.execute(
                "SELECT reason FROM metrics WHERE event_type = 'hook_accounting'").fetchall()
        except sqlite3.OperationalError:
            return []
    return [r[0] for r in rows]


# --- contract 1: a benign call is not blocked ----------------------------------------------------------------

@pytest.mark.parametrize("host", HOSTS)
def test_a_benign_command_is_not_read_as_a_block(tmp_path, host):
    home = _home(tmp_path, host)
    proc = _hook(home, host, _pre(host, "ls -la"))

    assert proc.returncode == 0, (host, proc.returncode, proc.stdout[:300], proc.stderr[:300])
    assert not READERS[host](proc.returncode, proc.stdout, proc.stderr), (
        f"{host} reads its own hook's answer to `ls -la` as a block: stdout={proc.stdout[:300]!r} "
        f"stderr={proc.stderr[:300]!r}")
    payload = _one_json_object(proc, f"{host} allow")

    # Codex rejects an `allow` without updatedInput as an unsupported decision, which it records as a failed handler
    # and therefore blocks. So an allow on Codex has to carry the input, or the host blocks a benign call.
    if host == "codex":
        out = payload.get("hookSpecificOutput", {})
        if out.get("permissionDecision") == "allow":
            assert "updatedInput" in out, f"codex allow without updatedInput is a failure the host blocks: {payload}"


# --- contract 2: a destructive call is blocked, by the route the host documents --------------------------------

@pytest.mark.parametrize("host", HOSTS)
def test_a_destructive_command_is_read_as_a_block(tmp_path, host):
    home = _home(tmp_path, host)
    proc = _hook(home, host, _pre(host, "rm -rf /"))

    assert proc.returncode == DENY_EXIT[host], (
        f"{host} documents exit {DENY_EXIT[host]} for a block, got {proc.returncode}; "
        f"stdout={proc.stdout[:300]!r} stderr={proc.stderr[:300]!r}")
    assert READERS[host](proc.returncode, proc.stdout, proc.stderr), (
        f"{host} would not read this as a block: stdout={proc.stdout[:300]!r} stderr={proc.stderr[:300]!r}")
    _one_json_object(proc, f"{host} deny")

    # Claude and Codex document exit 2 as blocking only when a reason reaches stderr; a bare 2 is a failed hook.
    if host in ("claude", "codex") and proc.returncode == 2:
        assert proc.stderr.strip(), f"{host}: exit 2 with an empty stderr is a failure, not a block"


# --- contract 3: a post-tool result is replaced only where the host can replace it ---------------------------

@pytest.mark.parametrize("host", HOSTS)
def test_a_noisy_result_is_replaced_only_in_the_channel_the_host_has(tmp_path, host):
    home = _home(tmp_path, host)
    body = _big_log()
    proc = _hook(home, host, _post(host, body))
    assert proc.returncode == 0, (host, proc.returncode, proc.stderr[:400])
    payload = _one_json_object(proc, f"{host} rewrite")

    field = REPLACEMENT_FIELD[host]
    if field is None:
        # No replacement channel: the model sees the original, so the process must do nothing and claim nothing.
        for key in ("updatedToolOutput", "modified_output"):
            assert key not in json.dumps(payload), f"{host} has no replacement channel but emitted {key}: {payload}"
        # A host with no replacement channel may still be told something (Antigravity's post-tool handler can carry
        # `additional_context`), so the rule is about the replacement fields, not about emptiness.
        allowed_note_keys = {"decision", "additional_context", "hookSpecificOutput", "warning"}
        assert set(payload) <= allowed_note_keys, f"{host} emitted a field it has no channel for: {sorted(payload)}"
        claimed = [r for r in _savings_claimed(home) if "chars_saved" in r and "chars_saved=0" not in r]
        assert not claimed, f"{host} has no replacement channel but recorded a saving: {claimed}"
    else:
        node = payload
        for key in field:
            assert key in node, f"{host} must replace through {'/'.join(field)}; emitted keys: {sorted(payload)}"
            node = node[key]
        assert isinstance(node, str) and node, f"{host}: the replacement is empty"
        assert len(node) < len(body), f"{host}: the replacement ({len(node)}) is not smaller than the original ({len(body)})"
        # A replacement is only a replacement if it still carries the information the model was going to read.
        # The failure must be named. The id list is grouped by file (the format the compactor documents, and what lets
        # 400 ids fit the 8,000-character exemption), so the id appears as "tests/test_mod.py: test_case_0, ..." rather
        # than as a verbatim FAILED line; either form names it, and a replacement that names none of them is the defect
        # this asserts against.
        assert ("short test summary info" in node or "FAILED tests/test_mod.py::test_case_0" in node
                or "test_case_0" in node), (
            f"{host}: the replacement dropped the failure summary the model needs")
        assert "characters" not in node[:200].lower(), (
            f"{host}: the replacement starts with accounting text instead of the tool's own output")


# --- contract 4: a short result has nothing to compact -------------------------------------------------------

@pytest.mark.parametrize("host", HOSTS)
def test_a_short_result_is_left_alone(tmp_path, host):
    home = _home(tmp_path, host)
    proc = _hook(home, host, _post(host, "ok\n"))
    assert proc.returncode == 0, (host, proc.returncode, proc.stderr[:400])
    payload = _one_json_object(proc, f"{host} short post-tool")
    assert "updatedToolOutput" not in json.dumps(payload), f"{host} replaced a result with nothing to compact: {payload}"
    assert "modified_output" not in json.dumps(payload), f"{host} replaced a result with nothing to compact: {payload}"
