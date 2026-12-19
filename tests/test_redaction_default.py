"""Strict redaction is the default, and that default is load-bearing.

Decided deliberately (supervisor decision, 16 Dec 2026): generic credential assignments are redacted before the model
sees them and before an artifact is stored. The cost is named - strict also redacts non-secret assignments in code - and
the loose policy stays reachable only as an explicit opt-out. These tests fail if a refactor flips the default back.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_config_default_is_strict_redaction_and_not_strict_policy():
    """Two switches, deliberately separate: redaction is strict by default, command blocking is not."""
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake.config import HookBrakeConfig

    cfg = HookBrakeConfig()
    assert cfg.strict_redaction is True
    assert cfg.strict_policy is False


def test_generic_assignments_are_redacted_by_default_in_a_real_wrap(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "HOOKBRAKE_HOME": str(tmp_path / ".hb"),
           "PYTHONPATH": str(ROOT / "src"), "PATH": os.environ.get("PATH", "")}
    # A Python child, not `bash -c`: on Windows `bash` is WSL, and the runner has no distribution, so the test
    # measured WSL's error instead of the redaction.
    script = "import sys;sys.stdout.write('password=hunter2-supersecret-value\\nAKIAIOSFODNN7EXAMPLE\\n')"
    out = subprocess.run([sys.executable, "-m", "hookbrake.cli", "wrap", "--", sys.executable, "-c", script],
                         cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=90)
    assert out.returncode == 0, out.stderr
    assert "hunter2-supersecret-value" not in out.stdout
    assert "AKIAIOSFODNN7EXAMPLE" not in out.stdout
    assert "REDACTED" in out.stdout


def test_the_loose_policy_is_reachable_as_an_explicit_opt_out(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text("strict_redaction = false\n")
    env = {**os.environ, "HOME": str(home), "HOOKBRAKE_HOME": str(home),
           "PYTHONPATH": str(ROOT / "src"), "PATH": os.environ.get("PATH", "")}
    out = subprocess.run([sys.executable, "-m", "hookbrake.cli", "wrap", "--", sys.executable, "-c",
                          "import sys;sys.stdout.write('password=hunter2-supersecret-value\\n')"],
                         cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=90)
    assert out.returncode == 0, out.stderr
    assert "hunter2-supersecret-value" in out.stdout, "the opt-out must still work"
