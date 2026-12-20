"""The gate exists, it is one command, and it cannot pass by skipping work.

The pre-push hook cannot fire in this environment (git runs with `-c core.hooksPath=/dev/null`), so the control is
`tools/push.sh`: gate first, push only if it passes. These tests keep the gate honest rather than trusting it.
"""
from __future__ import annotations

import importlib.util
import sys

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "pregate.py"

# tools/push.sh is a POSIX shell script and the gate is not a Windows surface: on a Windows runner `bash`
# resolves to WSL, which is not installed there. Skipped with the reason stated, not silenced.
_posix_gate_only = pytest.mark.skipif(
    sys.platform == "win32",
    reason="tools/push.sh is a POSIX shell script; the gate is not a Windows surface (bash on Windows is WSL)",
)


def _tool():
    spec = importlib.util.spec_from_file_location("pregate", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["pregate"] = module
    spec.loader.exec_module(module)
    return module


def test_every_python_file_in_the_tree_compiles():
    pregate = _tool()
    failures, count = pregate.compile_everything()
    assert failures == [], failures[:5]
    assert count > 300, f"the gate compiled only {count} files; it should cover the whole tree"


def test_the_gate_covers_the_whole_tree_not_a_sample():
    pregate = _tool()
    _failures, count = pregate.compile_everything()
    on_disk = sum(1 for d in ("src", "tests", "tools") for _ in (ROOT / d).rglob("*.py"))
    assert count == on_disk


def test_the_suite_is_run_in_chunks_that_cover_every_test_file():
    pregate = _tool()
    chunks = pregate._chunks()
    covered = " ".join(chunks).split()
    assert sorted(covered) == sorted(str(p) for p in (ROOT / "tests").glob("test_*.py"))


def test_the_push_wrapper_refuses_to_push_when_the_gate_fails():
    wrapper = (ROOT / "tools" / "push.sh").read_text()
    assert "tools/pregate.py" in wrapper
    assert "refused" in wrapper
    assert wrapper.index("pregate.py") < wrapper.index("git push"), "the gate must run before the push"


def test_the_hook_is_committed_even_though_this_environment_disables_it():
    hook = ROOT / ".githooks" / "pre-push"
    assert hook.is_file()
    assert "tools/pregate.py" in hook.read_text()


def test_the_wrapper_asks_the_gate_how_many_parts_it_needs():
    """The count is a property of the machine, and the two must not drift.

    push.sh used to hard-code four; when the box dropped to one core a quarter of the suite stopped fitting inside a
    call, so the gate needs eight parts and the wrapper has to know that without being edited separately.
    """
    gate = _tool()
    wrapper = (ROOT / "tools" / "push.sh").read_text(encoding="utf-8")
    assert "pregate.py --print-parts" in wrapper, "the wrapper must ask the gate rather than count for itself"
    assert "for n in 1 2 3 4" not in wrapper, "a hard-coded count is what drifted"
    # The number of parts is a property of the machine: eight on this box at its slowest, two on a CI runner.
    # Asserting "at least four" tested this machine rather than the property, and failed on every runner leg.
    assert gate.parts() >= 1
    # The parts are disjoint slices: every test file appears in exactly one of them.
    seen = []
    for part in range(1, gate.parts() + 1):
        seen.extend(gate._files_for(part))
    assert len(seen) == len(set(seen)), "a file appears in more than one part"
    every = sorted(str(p) for p in (ROOT / "tests").glob("test_*.py"))
    assert sorted(seen) == every, "a test file is in no part at all"


def test_the_wrapper_is_given_every_part_to_check():
    """The wrapper loops over what --print-parts prints, so that list must name every part, not just the count.

    It printed the count once. The wrapper then checked a single marker - the last part's - and reported that every part
    covered the tree, so a stale marker for any other part was never noticed.
    """
    import subprocess

    out = subprocess.run([sys.executable, str(ROOT / "tools" / "pregate.py"), "--print-parts"],
                         capture_output=True, text=True, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr
    listed = [int(n) for n in out.stdout.split()]
    import importlib.util
    spec = importlib.util.spec_from_file_location("pregate_probe", ROOT / "tools" / "pregate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert listed == list(range(1, module.parts() + 1)), listed
    wrapper = (ROOT / "tools" / "push.sh").read_text(encoding="utf-8")
    assert "no usable parts" in wrapper, "the wrapper must refuse an empty or malformed part list"


@_posix_gate_only
def test_the_wrapper_refuses_when_a_part_marker_is_missing(tmp_path):
    """The check is tested by making it fail, not by reading it.

    The wrapper once asserted coverage it had not performed: --print-parts gave it the count, it looped over that, and it
    checked one marker while reporting every part. So this deletes a marker and requires the refusal to name it. The
    remote is a dead address on purpose: if the wrapper ever stops refusing, the test fails on the refusal rather than
    pushing anywhere.
    """
    import os
    import subprocess

    # The wrapper keys its markers on HEAD plus whether the tree is dirty, so the test computes the same value rather
    # than assuming a clean tree (it is not clean while this test is being written).
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    if dirty:
        head += "+dirty"
    # Which parts exist is the gate's answer, not this machine's: writing markers for 1..8 and deleting part 3 tests
    # nothing on a runner that has two parts, where no marker is missing and the wrapper pushes instead of refusing.
    import importlib.util
    spec = importlib.util.spec_from_file_location("pregate_probe", ROOT / "tools" / "pregate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    missing = 1
    for n in range(1, gate.parts() + 1):
        if n != missing:
            (tmp_path / f"pregate-part{n}.ok").write_text(head + "\n", encoding="utf-8")
    out = subprocess.run(["bash", str(ROOT / "tools" / "push.sh"), "--parts", "https://example.invalid/none.git",
                          "no-such-branch"], cwd=str(ROOT), capture_output=True, text=True,
                         env=dict(os.environ, TMPDIR=str(tmp_path)))
    assert out.returncode != 0, out.stdout
    assert "refused" in out.stdout and f"missing: {missing}" in out.stdout, out.stdout + out.stderr
    assert "To https" not in out.stdout and "git push" not in out.stdout


@_posix_gate_only
def test_the_wrapper_refuses_an_empty_part_list(tmp_path):
    """No markers at all is a refusal, not a vacuous pass: a loop over nothing checks nothing."""
    import os
    import subprocess

    out = subprocess.run(["bash", str(ROOT / "tools" / "push.sh"), "--parts", "https://example.invalid/none.git",
                          "no-such-branch"], cwd=str(ROOT), capture_output=True, text=True,
                         env=dict(os.environ, TMPDIR=str(tmp_path)))
    assert out.returncode != 0, out.stdout
    assert "refused" in out.stdout, out.stdout + out.stderr
    assert "missing: 1" in out.stdout, out.stdout
