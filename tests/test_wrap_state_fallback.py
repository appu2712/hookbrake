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


def test_it_falls_back_to_a_state_directory_outside_the_working_tree(tmp_path):
    """The fallback must be writable and must not sit in the working tree: `<cwd>/.hookbrake` is stageable by git."""
    _wrap(tmp_path, _env("/nonexistent-readonly", tmp_path), "bash", "-c", "echo x")
    assert not (tmp_path / ".hookbrake").exists()
    from hookbrake.config import fallback_state_dir

    alt = fallback_state_dir(tmp_path)
    assert (alt / "state.db").exists(), "the fallback store should be created where it belongs"


def test_the_commands_own_exit_code_is_preserved(tmp_path):
    out = _wrap(tmp_path, _env("/nonexistent-readonly", tmp_path), "bash", "-c", "exit 3")
    assert out.returncode == 3


def test_when_no_store_can_be_opened_at_all_it_runs_unwrapped_and_says_so(tmp_path, monkeypatch, capfd):
    """Both the configured home and the fallback unreachable: the command still runs, unwrapped, and says so."""
    import hookbrake.config as hbconfig
    from hookbrake import wrapper

    blocked = tmp_path / "blocked"
    blocked.mkdir()
    blocked.chmod(0o500)
    monkeypatch.setenv("HOME", str(blocked / "home"))
    monkeypatch.setenv("HOOKBRAKE_HOME", str(blocked / "home" / ".hookbrake"))
    monkeypatch.setattr(hbconfig, "fallback_state_dir", lambda cwd=None: blocked / "alt")
    try:
        rc = wrapper.run_wrapped_command(["bash", "-c", "echo still-runs"], cwd=str(blocked))
    finally:
        blocked.chmod(0o700)
    err = capfd.readouterr()
    assert rc == 0
    assert "still-runs" in err.out
    assert "running the command unwrapped" in err.err


def test_unavailable_store_does_not_skip_stateless_firewall(monkeypatch, tmp_path, capsys):
    from hookbrake import wrapper
    from hookbrake.firewall import FirewallResult
    monkeypatch.setattr(wrapper, '_open_state_store', lambda *_: None)
    monkeypatch.setattr(wrapper, 'check_pre_tool_firewall',
                        lambda *_: FirewallResult(False, 'deny', 'synthetic refusal', 'test-policy'))
    def unexpected(*_):
        raise AssertionError('a refused command was dispatched')
    monkeypatch.setattr(wrapper, '_run_unwrapped', unexpected)
    assert wrapper.run_wrapped_command(['echo','ordinary test input'],cwd=str(tmp_path))==2
    assert 'synthetic refusal' in capsys.readouterr().err
