"""Fifth directive, section 14: the task set covers every family and pins every starting state."""

from __future__ import annotations

from hookbrake import bench_tasks, harness


def test_every_family_the_directive_names_has_a_task():
    assert bench_tasks.uncovered_families() == []


def test_the_family_set_matches_the_harness_families():
    assert set(bench_tasks.FAMILIES) == set(harness.TASK_FAMILIES)


def test_every_task_maps_to_a_known_category():
    unknown = [t.name for t in bench_tasks.TASKS if bench_tasks.family_of(t) == ""]
    assert not unknown, unknown


def test_negative_controls_exist_and_are_not_counted_as_family_coverage():
    controls = bench_tasks.negative_controls()
    assert len(controls) >= 3
    # a control is a task compaction must leave alone, whatever family it belongs to
    assert all(t.negative_control for t in controls)
    assert sum(1 for t in controls if bench_tasks.family_of(t) == "negative-control") >= 3


def test_pinned_state_is_written_and_is_deterministic(tmp_path):
    task = next(t for t in bench_tasks.TASKS if t.files)
    bench_tasks.materialise(task, tmp_path)
    first = {rel: (tmp_path / rel).read_text(encoding='utf-8') for rel, _ in task.files}
    bench_tasks.materialise(task, tmp_path)
    second = {rel: (tmp_path / rel).read_text(encoding='utf-8') for rel, _ in task.files}
    assert first == second == {rel: content for rel, content in task.files}


def test_the_first_run_plan_covers_every_arm_every_task_and_every_repeat():
    plan = bench_tasks.first_run_plan(repeats=2)
    assert plan["uncovered_families"] == []
    assert len(plan["arms"]) == len(harness.ARMS)
    assert len(plan["schedule"]) == len(harness.ARMS) * 2
    assert set(plan["tasks"]) == {t.name for t in bench_tasks.TASKS}
    assert plan["provider_usage"] is None
    assert "no arm has been run against a provider" in plan["note"]


def test_the_plan_carries_the_primary_metric_wording():
    plan = bench_tasks.first_run_plan(repeats=1)
    assert "per successful task" in plan["primary_metric"]
    assert "failures included" in plan["primary_metric"]


def test_family_commands_are_runnable_shapes():
    commands = bench_tasks.family_commands()
    assert {c["family"] for c in commands} == set(bench_tasks.FAMILIES)
    for entry in commands:
        assert entry["command"][:2] == ["python3", "tools/run_bench.py"]
        assert entry["tasks"]


def test_the_negative_control_family_is_a_family_the_runner_accepts():
    assert "negative-control" in bench_tasks.FAMILIES
    assert "negative-control" in harness.TASK_FAMILIES
    assert len(bench_tasks.tasks_for("negative-control")) >= 3
    assert bench_tasks.uncovered_families() == []


def test_every_family_has_a_runnable_command_including_the_controls():
    commands = bench_tasks.family_commands()
    assert "negative-control" in {c["family"] for c in commands}
