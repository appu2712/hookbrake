"""The wrapper must run the command even when it cannot open its state store.

Found in W2 path B: the agent invoked `hookbrake wrap -- bash task.sh` inside the host sandbox, where the home directory
is read-only, and the wrapper printed "cannot open state store" and ran nothing. That breaks the only no-installation
route, and it fails in the worst way - a command that silently never ran.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PY_EXE = sys.executable


def _wrap(cwd: Path, env: dict, *cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", *cmd], cwd=str(cwd), env=env,
                          capture_output=True, text=True, timeout=120)


def _env(home: str, tmp_path: Path) -> dict:
    return {**os.environ, "HOME": home, "HOOKBRAKE_HOME": f"{home}/.hookbrake",
            "PYTHONPATH": str(ROOT / "src"), "PATH": os.environ.get("PATH", "")}


def test_the_command_runs_when_the_home_directory_is_unwritable(tmp_path):
    out = _wrap(tmp_path, _env("/nonexistent-readonly", tmp_path), "bash", "-c", "echo hello-from-task")
    assert "hello-from-task" in out.stdout, out.stderr
    assert out.returncode == 0


def test_it_falls_back_to_a_state_directory_next_to_the_command(tmp_path):
    _wrap(tmp_path, _env("/nonexistent-readonly", tmp_path), "bash", "-c", "echo x")
    assert (tmp_path / ".hookbrake" / "state.db").exists(), "a writable workspace is the location to use"


def test_the_commands_own_exit_code_is_preserved(tmp_path):
    out = _wrap(tmp_path, _env("/nonexistent-readonly", tmp_path), "bash", "-c", "exit 3")
    assert out.returncode == 3


def test_when_no_store_can_be_opened_at_all_it_runs_unwrapped_and_says_so(tmp_path):
    """Both locations unwritable: the command still runs, and the warning says it was not optimised."""
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    blocked.chmod(0o500)
    env = _env(str(blocked / "home"), blocked)
    out = _wrap(blocked, env, "bash", "-c", "echo still-runs")
    blocked.chmod(0o700)
    assert "still-runs" in out.stdout
    assert "running the command unwrapped" in out.stderr
