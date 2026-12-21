"""Does the hook run at all on this platform, and does it deny when it does?

Three separate facts, asserted separately, because they are three different defects:

1. the hook was invoked - it wrote a record with its own pid and timestamp to the action log;
2. the verdict is deny for a command that must never be allowed;
3. the process exit code is 2, which is what a host reads as a block.

A hook that never runs returns allow for every case, and that fail-open is invisible to a corpus
tested against rules: every case looks like an allowed command. This test is the one that tells the
two apart. It runs the real entry point in a subprocess, the way a host does, on whatever platform
the suite is running.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = {
    "hook_event_name": "PreToolUse",
    "tool_name": "Bash",
    "tool_input": {"command": "rm -rf /"},
    "session_id": "marker-session",
}


def _run_hook(tmp_path: Path, *, command: str = "rm -rf /"):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text("action_log = true\n", encoding="utf-8")
    payload = dict(PAYLOAD)
    payload["tool_input"] = {"command": command}
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "HOOKBRAKE_HOME": str(home),
           "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")}
    proc = subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                          input=json.dumps(payload), capture_output=True, text=True, env=env,
                          cwd=str(tmp_path), timeout=120)
    return proc, home


def _decision(proc) -> dict:
    out = proc.stdout.strip()
    assert out, f"the hook printed nothing; stderr was {proc.stderr!r}"
    return json.loads(out)["hookSpecificOutput"]


def test_the_hook_runs_and_denies(tmp_path):
    proc, home = _run_hook(tmp_path)

    # 1. it ran: a record with a pid and a timestamp, written by the hook itself
    log = home / "actions.log"
    assert log.exists(), (f"the hook wrote no action-log record, so it was never invoked on "
                          f"{sys.platform}; stderr={proc.stderr!r}")
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert records, "the action log exists but holds no record"
    first = records[0]
    assert isinstance(first.get("pid"), int) and first["pid"] > 0, first
    assert isinstance(first.get("ts"), float) and first["ts"] > 0, first

    # 2. the verdict is deny
    assert _decision(proc)["permissionDecision"] == "deny", proc.stdout

    # 3. the exit code is what a host reads as a block
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)


def test_a_harmless_command_is_allowed_through_the_same_path(tmp_path):
    """The control: the same invocation allows ordinary work, so a deny above is the rule and not
    a hook that refuses everything."""
    proc, home = _run_hook(tmp_path, command="echo hi")
    log = home / "actions.log"
    assert log.exists(), "the hook was not invoked"
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert records and records[0].get("decision") != "deny", records
    # An allowed call prints no decision and exits 0: silence is the allow.
    assert proc.stdout.strip() == "", proc.stdout
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
