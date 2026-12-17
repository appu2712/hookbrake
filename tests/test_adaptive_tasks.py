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
    materialise(task, root, overlay=task.fix)
    second = run_suite(root)
    assert task.masked_until_fixed in second, second


def test_the_task_states_what_must_be_discovered_and_why_it_cannot_be_handed_over():
    for task in bench_adaptive.TASKS:
        assert task.discoverable and task.discoverable.endswith(".")
        assert task.not_handable and task.not_handable.endswith(".")
        assert ". " not in task.discoverable, "one sentence, not a paragraph"


def test_the_prompt_does_not_contain_the_answer():
    for task in bench_adaptive.TASKS:
        for token in (task.masked_until_fixed, "percent", "round"):
            assert token not in task.prompt, (task.name, token)
