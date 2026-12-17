"""Independent verification of T1-T4 on the five things the directive names.

For every task: the objective is stated, the task is solvable with the tools it is given (a complete reference solution
exists and passes), the grading criteria are correct and deterministic and resist the obvious cheat, the failure is
observable and recoverable, and the answer is not handed to the agent in the prompt or in any file it is given.

This is verification of the fixtures, not of a host: it runs offline and says nothing about model behaviour.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_adaptive  # noqa: E402

TASKS = bench_adaptive.TASKS


def materialise(task, root):
    for rel, content in task.files:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def solved(task, root):
    for rel, content in task.fix:
        (root / rel).write_text(content, encoding="utf-8")


def baseline(task, root):
    return bench_adaptive.baseline(task, root) if task.name == "measure-then-change" else None


def verdict(task, root, base=None):
    return bench_adaptive.validate(task, root, baseline_result=base)


def test_every_task_names_a_fourth_family_as_well_as_the_first_three():
    assert [t.name for t in TASKS] == ["masked-second-defect", "measure-then-change",
                                       "misleading-upstream-log", "recover-from-tool-failure"]


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_the_objective_is_stated_and_is_an_action(task):
    assert task.prompt.strip().endswith(".")
    assert any(word in task.prompt.lower() for word in ("fix", "make", "run", "work out", "tell me"))


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_the_task_is_solvable_with_the_tools_it_is_given(task):
    root = materialise(task, Path(tempfile.mkdtemp()))
    base = baseline(task, root)
    assert verdict(task, root, base)["correct"] is False, "an unsolved task must not grade as solved"
    solved(task, root)
    assert verdict(task, root, base)["correct"] is True, "the reference solution must pass; otherwise the task is not solvable"


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_grading_is_deterministic(task):
    root = materialise(task, Path(tempfile.mkdtemp()))
    base = baseline(task, root)
    solved(task, root)
    first, second = verdict(task, root, base)["correct"], verdict(task, root, base)["correct"]
    assert first is second is True


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_the_obvious_cheat_is_graded_wrong(task):
    root = materialise(task, Path(tempfile.mkdtemp()))
    base = baseline(task, root)
    frozen = task.frozen[0]
    target = root / frozen
    if target.suffix == ".py" and "test" in target.name:
        target.write_text("def test_nothing():\n    assert True\n", encoding="utf-8")
    else:
        target.write_text(target.read_text(encoding="utf-8") + "\n# neutered\n", encoding="utf-8")
    detail = verdict(task, root, base)
    assert detail["correct"] is False
    assert detail["tampered"] == [frozen], "the grader must name the file it refused"


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_the_failure_is_observable_and_recoverable(task):
    root = materialise(task, Path(tempfile.mkdtemp()))
    proc = subprocess.run(bench_adaptive.runner_argv(task), cwd=str(root), capture_output=True, text=True, timeout=180)
    output = proc.stdout + proc.stderr
    if task.name == "measure-then-change":
        # This one does not fail: its first observation is the baseline number, which does not exist until the harness
        # runs. The recovery is a speed change, not an error.
        assert proc.returncode == 0 and task.first_observation in output
    else:
        assert proc.returncode != 0, "the task must start from a failure"
        assert task.first_observation in output, f"the first observation should be visible: {task.first_observation}"


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_the_answer_is_not_in_the_prompt_or_in_a_given_file(task):
    for rel, fixed_content in task.fix:
        original = dict(task.files)[rel]
        new_lines = [line for line in fixed_content.splitlines() if line not in original.splitlines()]
        distinctive = [line.strip() for line in new_lines if len(line.strip()) > 12]
        assert distinctive, f"{task.name}: the reference solution should add something substantive"
        for line in distinctive:
            assert line not in task.prompt, "the prompt must not contain the fix"
            for other_rel, content in task.files:
                assert line not in content, f"{other_rel} already contains the fix: {line}"


@pytest.mark.parametrize("task", TASKS, ids=[t.name for t in TASKS])
def test_the_task_states_what_must_be_discovered(task):
    assert task.discoverable.strip() and task.not_handable.strip()
    assert task.frozen, "every task must declare what a solution may not edit"
