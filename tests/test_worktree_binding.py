"""The tests must exercise the worktree they live in, not whichever checkout an editable install points at.

A virtualenv `.pth` entry for a different checkout made a full green run measure the wrong package. That is not a
cosmetic problem: it produces confident numbers for code nobody changed. This test fails loudly instead.
"""
from __future__ import annotations

import os

import subprocess
import sys
from pathlib import Path

import hookbrake

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = (ROOT / "src" / "hookbrake" / "__init__.py").resolve()


def _package_provenance() -> tuple:
    """(ok, detail) for "the package under test is this worktree's code", in either run mode.

    Two modes are legitimate. With `PYTHONPATH=src` (or an editable install into this tree) the package IS
    `src/hookbrake`. With a plain `pip install .` - what CI does - the package is a copy in site-packages, and the
    property that matters is that the copy is this tree's code, so every module is compared byte for byte.

    The first version asserted the first mode only, so it failed on CI for a reason that said nothing about the code -
    the same defect as the guard in conftest.py: a check that assumes one run mode.
    """
    pkg = Path(hookbrake.__file__).resolve().parent
    source = ROOT / "src" / "hookbrake"
    if pkg == source:
        return True, "imported from this worktree's src"
    for parent in pkg.parents:
        if (parent / ".git").exists():
            return False, f"imported from another checkout: {pkg}"
    modules = sorted(source.glob("*.py"))
    differing = [m.name for m in modules if (pkg / m.name).is_file() and (pkg / m.name).read_bytes() != m.read_bytes()]
    missing = [m.name for m in modules if not (pkg / m.name).is_file()]
    if differing or missing:
        return False, (f"installed copy at {pkg} does not match this worktree: "
                       f"differing={differing[:3]} missing={missing[:3]}")
    return True, f"plain install of this worktree's sources, byte-identical ({len(modules)} modules)"


def test_imported_package_is_this_worktree():
    ok, detail = _package_provenance()
    assert ok, (
        f"{detail}. Run with PYTHONPATH=<worktree>/src, or through tools/overnight_suite.py which binds it for you. "
        "Numbers measured against another checkout are not evidence about this one."
    )


def test_the_harness_binds_its_own_worktree_even_with_a_foreign_pythonpath(tmp_path):
    """A stale editable install in the venv must not be able to win: the harness prepends its own src and proves it."""
    harness = ROOT / "tools" / "overnight_suite.py"
    # The real environment with only PYTHONPATH pointed at a foreign checkout: a POSIX-shaped stub has no SYSTEMROOT
    # or TEMP on Windows, where a child Python cannot start at all.
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path),
           "PYTHONPATH": "/home/sandbox/work/hb-arm/src"}
    result = subprocess.run([sys.executable, str(harness), str(tmp_path / "out"), "--probe"], cwd=str(ROOT),
                            env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert f"IMPORTED {EXPECTED}" in result.stdout, result.stdout


def test_recorded_chunk_logs_name_the_imported_package(tmp_path):
    """Every log line the harness writes carries the resolved package path, so a log cannot be read out of context."""
    harness = (ROOT / "tools" / "overnight_suite.py").read_text(encoding='utf-8')
    assert 'log.write(f"ARGS ' in harness and "IMPORTED {resolved}" in harness


def test_the_provenance_check_accepts_a_plain_install_of_this_tree_and_rejects_a_foreign_one(tmp_path, monkeypatch):
    """Both branches, exercised without depending on how this machine happens to be set up."""
    import shutil

    import hookbrake as pkg

    source = ROOT / "src" / "hookbrake"

    plain = tmp_path / "site-packages" / "hookbrake"
    plain.mkdir(parents=True)
    for module in source.glob("*.py"):
        shutil.copy2(module, plain / module.name)
    monkeypatch.setattr(pkg, "__file__", str(plain / "__init__.py"))
    ok, detail = _package_provenance()
    assert ok, detail

    (plain / "cli.py").write_text("# drifted\n", encoding="utf-8")
    ok, detail = _package_provenance()
    assert not ok and "does not match" in detail, detail

    foreign = tmp_path / "other-checkout"
    (foreign / ".git").mkdir(parents=True)
    (foreign / "src" / "hookbrake").mkdir(parents=True)
    monkeypatch.setattr(pkg, "__file__", str(foreign / "src" / "hookbrake" / "__init__.py"))
    ok, detail = _package_provenance()
    assert not ok and "another checkout" in detail, detail
