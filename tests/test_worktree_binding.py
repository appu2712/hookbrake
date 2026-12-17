"""The tests must exercise the worktree they live in, not whichever checkout an editable install points at.

A virtualenv `.pth` entry for a different checkout made a full green run measure the wrong package. That is not a
cosmetic problem: it produces confident numbers for code nobody changed. This test fails loudly instead.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import hookbrake

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = (ROOT / "src" / "hookbrake" / "__init__.py").resolve()


def test_imported_package_lives_in_this_worktree():
    actual = Path(hookbrake.__file__).resolve()
    assert actual == EXPECTED, (
        f"imported hookbrake from {actual}, but this worktree's package is {EXPECTED}. "
        "Run with PYTHONPATH=<worktree>/src, or through tools/overnight_suite.py which binds it for you. "
        "Numbers measured against another checkout are not evidence about this one."
    )


def test_the_harness_binds_its_own_worktree_even_with_a_foreign_pythonpath(tmp_path):
    """A stale editable install in the venv must not be able to win: the harness prepends its own src and proves it."""
    harness = ROOT / "tools" / "overnight_suite.py"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHONPATH": "/home/sandbox/work/hb-arm/src"}
    result = subprocess.run([sys.executable, str(harness), str(tmp_path / "out"), "--probe"], cwd=str(ROOT),
                            env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert f"IMPORTED {EXPECTED}" in result.stdout, result.stdout


def test_recorded_chunk_logs_name_the_imported_package(tmp_path):
    """Every log line the harness writes carries the resolved package path, so a log cannot be read out of context."""
    harness = (ROOT / "tools" / "overnight_suite.py").read_text()
    assert 'log.write(f"ARGS ' in harness and "IMPORTED {resolved}" in harness
