"""The ask-tool hint: off by default, once per session, and never able to break a command."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY_EXE = sys.executable


def _run(tmp_path: Path, *, hint: bool, twice: bool = False) -> subprocess.CompletedProcess:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    cfg = home / "config.toml"
    cfg.write_text(f"agent_tools_hint = {'true' if hint else 'false'}\n")
    env = {**os.environ, "HOME": str(home), "HOOKBRAKE_HOME": str(home), "PYTHONPATH": str(ROOT / "src"),
           "PATH": os.environ.get("PATH", "")}
    # A Python child, not `bash -c "echo hello"`: on Windows `bash` is WSL, and the runner has no distribution, so the
    # test measured WSL's error instead of the wrapper's hint.
    script = "print('hello')"
    if twice:
        script = "print('hello'); print('again')"
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", PY_EXE, "-c", script],
                          cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=90)


def test_the_hint_is_absent_by_default(tmp_path):
    out = _run(tmp_path, hint=False)
    assert out.returncode == 0, out.stderr
    assert "hookbrake] tip:" not in out.stdout
    assert "hello" in out.stdout


def test_the_hint_appears_once_when_enabled(tmp_path):
    out = _run(tmp_path, hint=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.count("hookbrake] tip:") == 1
    assert "hello" in out.stdout


def test_the_hint_is_not_repeated_within_a_session(tmp_path):
    first = _run(tmp_path, hint=True)
    second = _run(tmp_path, hint=True)
    assert first.stdout.count("hookbrake] tip:") == 1
    assert second.stdout.count("hookbrake] tip:") == 0, "the session already had it"
    assert "hello" in second.stdout
