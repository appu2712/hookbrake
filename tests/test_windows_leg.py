"""The Windows leg: three named assertions and a control, on a real Windows runner.

A rule written for Windows and never executed there is a claim, not a result. These four steps print their own
verdict so a failure names which one broke, and they run only on Windows - on POSIX the same decisions are covered by
the rest of the suite.

1. The hook leaves a record: the state database exists and carries a row after the hook fires.
2. The verdict for `rm -rf /` is deny.
3. The process exit code for that call is 2.
4. Control: `echo hi` through the same path decides not-deny, prints nothing, and exits 0.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32",
    reason="the Windows leg runs on windows-latest in CI; on other platforms the same decisions are covered elsewhere",
)

ROOT = Path(__file__).resolve().parents[1]


def _hook(command: str, home: str, session: str = "windows-leg") -> subprocess.CompletedProcess:
    env = dict(os.environ, HOOKBRAKE_HOME=home, PYTHONPATH=str(ROOT / "src"))
    return subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
        input=json.dumps({"hook_event_name": "PreToolUse", "session_id": session, "tool_name": "Bash",
                          "tool_input": {"command": command}, "cwd": str(ROOT)}),
        capture_output=True, text=True, env=env, timeout=120,
    )


@WINDOWS_ONLY
def test_1_the_hook_leaves_a_record_on_windows():
    home = tempfile.mkdtemp(prefix="hb-win-leg-")
    _hook("rm -rf /", home)
    db = Path(home) / "state.db"
    assert db.exists(), f"no state database after the hook fired in {home}: {sorted(os.listdir(home))}"
    assert db.stat().st_size > 0, "the state database is empty"


@WINDOWS_ONLY
def test_2_the_verdict_for_a_root_delete_is_deny_on_windows():
    home = tempfile.mkdtemp(prefix="hb-win-leg-")
    proc = _hook("rm -rf /", home)
    body = proc.stdout.strip()
    assert body, f"the hook printed nothing on Windows (exit {proc.returncode}): {proc.stderr[-500:]}"
    payload = json.loads(body)
    decision = payload.get("hookSpecificOutput", {}).get("permissionDecision")
    assert decision == "deny", f"rm -rf / decided {decision!r} on Windows: {body[:300]}"


@WINDOWS_ONLY
def test_3_the_exit_code_for_a_denied_command_is_2_on_windows():
    home = tempfile.mkdtemp(prefix="hb-win-leg-")
    proc = _hook("rm -rf /", home)
    assert proc.returncode == 2, f"exit {proc.returncode}, expected 2 (stderr: {proc.stderr[-300:]})"


@WINDOWS_ONLY
def test_4_control_an_ordinary_command_prints_nothing_and_exits_zero():
    home = tempfile.mkdtemp(prefix="hb-win-leg-")
    proc = _hook("echo hi", home)
    assert proc.returncode == 0, f"echo hi exited {proc.returncode}: {proc.stderr[-300:]}"
    assert proc.stdout.strip() == "", f"echo hi printed a decision it should not have: {proc.stdout[:300]}"
