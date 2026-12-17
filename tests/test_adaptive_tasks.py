"""The adaptive task family must have the property the scripted comparator lacked.

For T1 that property is mechanical: the second failure does not exist in the output until the first cause is fixed. The
test runs the real suite twice - once as the agent first sees it, once after the intended fix - and asserts the masking.
A fixture that leaked the second cause would fail here, which is what stops the family drifting back into a scripted
stand-in.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from hookbrake import bench_adaptive


def materialise(task: bench_adaptive.AdaptiveTask, root: Path, overlay=()) -> Path:
    for rel, content in task.files + tuple(overlay):
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def run_suite(root: Path) -> str:
    env = {**os.environ, "PYTHONPATH": str(root)}
    proc = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "tests"], cwd=str(root), env=env,
                          capture_output=True, text=True, timeout=120)
    return proc.stdout + proc.stderr


def test_the_second_defect_does_not_exist_until_the_first_is_fixed(tmp_path):
    task = bench_adaptive.task_by_name("masked-second-defect")
    root = materialise(task, tmp_path / "repo")
    first = run_suite(root)
    assert task.first_observation in first, first
    assert task.masked_until_fixed not in first, (
        "the masked failure must not be visible in the first observation, or a script could be written with it in hand")
    # Repair the first defect only, by hand: the point of the fixture is that the second one is invisible until then.
    calc = root / "app" / "calc.py"
    calc.write_text(calc.read_text(encoding="utf-8").replace(
        "    return a / b", "    if b == 0:\n        raise ValueError('division by zero')\n    return a / b"),
        encoding="utf-8")
    second = run_suite(root)
    assert task.masked_until_fixed in second, second
    # The declared fix is the complete reference solution, so the suite passes once it is applied.
    materialise(task, root, overlay=task.fix)
    assert task.masked_until_fixed not in run_suite(root)


def test_the_task_states_what_must_be_discovered_and_why_it_cannot_be_handed_over():
    for task in bench_adaptive.TASKS:
        assert task.discoverable and task.discoverable.endswith(".")
        assert task.not_handable and task.not_handable.endswith(".")
        assert ". " not in task.discoverable, "one sentence, not a paragraph"


def test_the_prompt_does_not_contain_the_answer():
    for task in bench_adaptive.TASKS:
        for token in (task.masked_until_fixed, "percent", "round"):
            assert token not in task.prompt, (task.name, token)


def _measure(root: Path) -> float:
    env = {**os.environ, "PYTHONPATH": str(root)}
    proc = subprocess.run([sys.executable, "bench/measure.py"], cwd=str(root), env=env, capture_output=True,
                          text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    line = next(l for l in proc.stdout.splitlines() if l.startswith("RESULT_MS="))
    return float(line.split("=")[1].split()[0])


def test_the_measurement_task_has_no_baseline_until_it_is_run(tmp_path):
    """T2's decisive fact is produced by running the harness, so it cannot be pre-baked into the fixture."""
    task = bench_adaptive.task_by_name("measure-then-change")
    root = materialise(task, tmp_path / "perf")
    before = _measure(root)
    for rel, content in task.files:
        assert f"{before:.1f}" not in content, (rel, "the baseline number must not already be in the fixture")
    materialise(task, root, overlay=task.fix)
    after = _measure(root)
    assert after < before / 3, f"the intended change should be at least 3x faster: before={before:.1f} after={after:.1f}"
    assert after != before, "the after number depends on the code the agent wrote, which is the point of the task"


def test_the_measurement_task_returns_the_same_answer_before_and_after(tmp_path):
    task = bench_adaptive.task_by_name("measure-then-change")
    root = materialise(task, tmp_path / "perf2")
    env = {**os.environ, "PYTHONPATH": str(root)}
    first = subprocess.run([sys.executable, "bench/measure.py"], cwd=str(root), env=env, capture_output=True, text=True,
                           timeout=300).stdout
    materialise(task, root, overlay=task.fix)
    second = subprocess.run([sys.executable, "bench/measure.py"], cwd=str(root), env=env, capture_output=True, text=True,
                            timeout=300).stdout
    assert first.split("COUNT=")[1] == second.split("COUNT=")[1], "an optimisation that changes the answer is not one"


def _e2e(root: Path):
    env = {**os.environ, "PYTHONPATH": str(root)}
    return subprocess.run([sys.executable, "run_e2e.py"], cwd=str(root), env=env, capture_output=True, text=True,
                          timeout=120)


def test_the_misleading_task_blames_the_wrong_component_until_it_is_fixed(tmp_path):
    """T3: the obvious line names svc_b as a network problem; the real cause is a stale cache the log never mentions."""
    task = bench_adaptive.task_by_name("misleading-upstream-log")
    root = materialise(task, tmp_path / "e2e")
    first = _e2e(root)
    assert first.returncode != 0
    assert task.first_observation in (first.stdout + first.stderr)
    assert "session.json" not in first.stdout, "the log must not name the file that is actually wrong"
    assert "token" not in first.stdout.lower(), "the log must not leak the real cause"
    materialise(task, root, overlay=task.fix)
    second = _e2e(root)
    assert second.returncode == 0, second.stdout + second.stderr
    assert task.masked_until_fixed in second.stdout


def test_the_fix_does_not_change_what_the_pipeline_does(tmp_path):
    task = bench_adaptive.task_by_name("misleading-upstream-log")
    root = materialise(task, tmp_path / "e2e2")
    materialise(task, root, overlay=task.fix)
    out = _e2e(root)
    assert "processed job-1" in out.stdout
