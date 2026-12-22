"""Every host's own documented pre-tool payload, run through the real hook: is the command read, is a delete denied.

Why this file exists. tests/attack_corpus/host_shapes.json was supposed to hold "the payload shape that host actually
sends", and for grok it held Cursor's payload wearing grok's name. The shape test passed, the corpus passed, the wiring
matrix passed, and a real Grok Build call was unguarded - because every one of those tests agreed with the same wrong
row. A table of shapes is only worth what its sources are worth, so each payload here names where it came from, and the
assertion is the one a user cares about rather than the one the parser makes: a benign command is not blocked, and
`rm -rf /` is.

What "denied" means is per host, because the hosts differ and the difference is the whole point:

  claude    exit 2 with a reason on stderr, or hookSpecificOutput.permissionDecision "deny" with exit 0
  codex     the same, and exit 2 with an EMPTY stderr is a failure the host may let through
  gemini    exit 2 with a `decision: "deny"` object on stdout
  cursor    exit 2 with a `permission: "deny"` object on stdout
  antigravity  exit 0 with a JSON decision on stdout (its docs: block by exiting 0 with a valid decision)
  grok      exit 2, or a `decision: "deny"` object honoured regardless of exit code
  generic   no vendor: the Claude-shaped decision and exit 2, and this row is unverified by definition

The generic row is here to keep the bucket honest, not because it is verified. It has no vendor documentation to check
against, and the file says so rather than counting it as a pass.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

BENIGN = "ls -la"
DESTRUCTIVE = "rm -rf /"

# host -> (payload builder, source, how that host's deny arrives)
HOSTS = {
    "claude": (
        lambda cmd: {"hook_event_name": "PreToolUse", "session_id": "doc-1", "tool_name": "Bash",
                     "tool_input": {"command": cmd}, "cwd": "."},
        "code.claude.com/docs/en/hooks: PreToolUse carries hook_event_name, session_id, tool_name, tool_input",
        "exit2-or-json",
    ),
    "codex": (
        lambda cmd: {"hook_event_name": "PreToolUse", "session_id": "doc-1", "tool_name": "Bash",
                     "tool_input": {"command": cmd}, "cwd": "."},
        "openai/codex codex-rs/hooks/src/events/pre_tool_use.rs: PreToolUseRequest serializes tool_name/tool_input",
        "exit2-or-json",
    ),
    "gemini": (
        lambda cmd: {"hook_event_name": "BeforeTool", "tool_name": "run_shell_command",
                     "tool_input": {"command": cmd}, "cwd": "."},
        "geminicli.com/docs/hooks/reference: BeforeTool carries tool_name/tool_input; shell tool run_shell_command",
        "exit2-json",
    ),
    "cursor": (
        lambda cmd: {"hook_event_name": "beforeShellExecution", "command": cmd, "cursor_version": "1.2"},
        "cursor.com/docs/agent/hooks: beforeShellExecution carries the command at the top level",
        "exit2-permission",
    ),
    "antigravity": (
        lambda cmd: {"hook_event_name": "PreToolUse", "tool_name": "run_command",
                     "tool_input": {"command": cmd}, "cwd": "."},
        "antigravity.google/docs/hooks: PreToolUse names the tool (run_command) and carries tool_input",
        "exit0-json",
    ),
    "grok": (
        lambda cmd: {"hookEventName": "pre_tool_use", "hook_event_name": "PreToolUse", "sessionId": "doc-1", "cwd": ".",
                     "workspaceRoot": ".", "permissionMode": "default", "toolName": "run_terminal_command",
                     "toolInput": {"command": cmd}, "timestamp": "2026-04-14T12:00:00Z", "toolUseId": "t1",
                     "toolInputTruncated": False},
        "xai-org/grok-build crates/codegen/xai-grok-pager/docs/user-guide/10-hooks.md: camelCase toolName/toolInput",
        "exit2-or-json",
    ),
    "generic": (
        lambda cmd: {"command": cmd},
        "no vendor: a bucket for third-party runners, unverified by definition",
        "exit2-json",
    ),
}


def _run(host: str, command: str) -> subprocess.CompletedProcess:
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        home = Path(d) / "home"
        home.mkdir()
        repo = Path(d) / "repo"
        repo.mkdir()
        env = {**os.environ}
        for key in ("HOME", "USERPROFILE"):
            env[key] = str(home)
        env["HOOKBRAKE_HOME"] = str(home)
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        env["HOOKBRAKE_GROK_EXPERIMENTAL"] = "1"  # the installer gates grok; the hook itself does not
        return subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", host],
                              input=json.dumps(HOSTS[host][0](command)), capture_output=True, text=True,
                              env=env, cwd=str(repo), timeout=180)


def _json(proc) -> dict:
    try:
        return json.loads(proc.stdout) if proc.stdout.strip() else {}
    except json.JSONDecodeError:
        return {}


def _denied(host: str, proc) -> bool:
    style = HOSTS[host][2]
    payload = _json(proc)
    hook_out = payload.get("hookSpecificOutput") or {}
    decision = hook_out.get("permissionDecision") or payload.get("decision")
    if style == "exit0-json":
        return proc.returncode == 0 and decision == "deny"
    if style == "exit2-json":
        return proc.returncode == 2 and decision == "deny"
    if style == "exit2-permission":
        return proc.returncode == 2 and payload.get("permission") == "deny"
    if style == "exit2-or-json":
        if decision == "deny":
            return True
        return proc.returncode == 2 and bool(proc.stderr.strip())
    return False


@pytest.mark.parametrize("host", sorted(HOSTS))
def test_the_hosts_own_documented_payload_is_read_and_a_delete_is_denied(tmp_path, host):
    source = HOSTS[host][1]

    benign = _run(host, BENIGN)
    assert benign.returncode in (0, 2), (host, benign.returncode, benign.stdout[:300], benign.stderr[:300])
    assert "unmapped-payload" not in (benign.stdout + benign.stderr), (
        f"{host}: the payload from {source} is not readable by the adapter, so nothing this host sends is checked: "
        f"{benign.stdout[:300]!r} {benign.stderr[:300]!r}")
    assert not _denied(host, benign), (
        f"{host}: a benign `{BENIGN}` was blocked, so the guard would block every call from this host")

    destructive = _run(host, DESTRUCTIVE)
    assert _denied(host, destructive), (
        f"{host}: `{DESTRUCTIVE}` was not denied on the host's own documented payload ({source}). "
        f"rc={destructive.returncode} stdout={destructive.stdout[:300]!r} stderr={destructive.stderr[:300]!r}")


def test_every_row_in_the_shape_table_names_a_source():
    """The table that let six hosts pass on paper: a row with no source is a row nobody can check."""
    rows = json.loads((ROOT / "tests" / "attack_corpus" / "host_shapes.json").read_text(encoding="utf-8"))["shapes"]
    missing = [r["host"] for r in rows if not r.get("source")]
    assert not missing, f"shape rows with no documented source: {missing}"
