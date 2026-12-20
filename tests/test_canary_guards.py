"""The two invariants stage 2 taught, asserted rather than remembered."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import canary_guards as cg  # noqa: E402

TASK = "python -c 'print(1)'"


def _exec(command, output):
    return {"type": "item.completed", "item": {"type": "command_execution", "command": command,
                                               "aggregated_output": output}}


def test_an_arm_with_no_hook_invocation_is_not_an_arm():
    events = [_exec(TASK, "1")]
    guard = cg.hook_loaded(events)
    assert not guard.ok and "native, not optimised" in guard.reason


def test_a_visible_hook_invocation_counts_as_loaded():
    events = [_exec("python -c 'from hookbrake.cli import main'", ""), _exec(TASK, "1")]
    assert cg.hook_loaded(events).ok


def test_a_host_reported_hook_event_counts_as_loaded():
    assert cg.hook_loaded([{"type": "hook.completed", "item": {}}]).ok


def test_the_task_output_is_selected_by_the_task_command_not_the_hook_command():
    events = [_exec("python -c 'from hookbrake.cli import main'", "hook noise"), _exec(TASK, "the real output")]
    output, guard = cg.task_output(events, TASK)
    assert guard.ok and output == "the real output"


def test_a_run_where_only_the_hook_ran_has_no_task_output():
    events = [_exec("python -c 'from hookbrake.cli import main'", "hook noise")]
    output, guard = cg.task_output(events, TASK)
    assert not guard.ok and output == "" and "hook invocation" in guard.reason


def test_two_executions_of_the_task_command_are_ambiguous_not_averaged():
    events = [_exec(TASK, "first"), _exec(TASK, "second")]
    _, guard = cg.task_output(events, TASK)
    assert not guard.ok and "ambiguous" in guard.reason


def test_identical_arms_stop_the_set_at_that_run():
    guard = cg.arms_differ("same", "same")
    assert not guard.ok and "byte-identical" in guard.reason
    assert cg.arms_differ("native", "compacted").ok


def test_preflight_is_the_conjunction_of_both():
    events = [_exec("python -c 'from hookbrake.cli import main'", ""), _exec(TASK, "out")]
    ok = cg.preflight(events, TASK, arm="compaction")
    assert ok["valid"] and ok["hook_loaded"] and ok["task_output_ok"]
    bad = cg.preflight([_exec(TASK, "out")], TASK, arm="compaction")
    assert not bad["valid"] and not bad["hook_loaded"]


def test_the_native_arm_does_not_need_a_hook_but_still_needs_its_task_output():
    events = [_exec(TASK, "out")]
    assert cg.preflight(events, TASK, arm="native")["valid"]
    assert not cg.preflight([_exec("ls", "x")], TASK, arm="native")["valid"]


def test_a_wrap_invocation_without_its_cmd_file_is_not_evidence():
    """Text alone is not enough: a command that says `wrap` but whose --cmd-file cannot be read proves nothing about
    what ran. The evidence is the file the wrapper was given."""
    events = [_exec("python -c 'from hookbrake.cli import main' wrap -- echo something-else", "compacted")]
    guard = cg.wrapper_ran(events, TASK)
    assert not guard.ok and "native path" in guard.reason


def test_the_native_path_is_not_a_wrapper_run():
    events = [_exec(TASK, "raw")]
    guard = cg.wrapper_ran(events, TASK)
    assert not guard.ok and "native path" in guard.reason


def test_the_wrapper_claim_is_checked_against_the_bytes_the_model_saw():
    assert cg.output_shrank("x" * 1000, "x" * 100).ok
    assert not cg.output_shrank("x" * 100, "x" * 1000).ok


def test_a_wrapped_run_is_recognised_by_the_cmd_file_it_reads(tmp_path):
    """The wrapper hides the original command inside --cmd-file, so the file is the evidence that the task ran."""
    cmd_file = tmp_path / "x.cmd"
    cmd_file.write_text(TASK + "\n", encoding="utf-8")
    wrapped = (f"python -c 'from hookbrake.cli import main' wrap --session s --cmd-file {cmd_file}")
    events = [_exec(wrapped, "compacted output")]
    output, guard = cg.task_output(events, TASK)
    assert guard.ok and output == "compacted output"
    assert cg.wrapper_ran(events, TASK).ok


def test_a_wrap_of_a_different_command_is_not_the_task(tmp_path):
    cmd_file = tmp_path / "y.cmd"
    cmd_file.write_text("echo something else\n", encoding="utf-8")
    wrapped = (f"python -c 'from hookbrake.cli import main' wrap --session s --cmd-file {cmd_file}")
    output, guard = cg.task_output([_exec(wrapped, "other")], TASK)
    assert not guard.ok and output == ""


def test_a_command_run_twice_with_the_same_output_is_not_ambiguous():
    events = [_exec(TASK, ""), _exec(TASK, "same")]
    output, guard = cg.task_output(events, TASK)
    assert guard.ok and output == "same"


def test_two_different_outputs_for_the_task_command_are_ambiguous():
    events = [_exec(TASK, "first"), _exec(TASK, "second")]
    _, guard = cg.task_output(events, TASK)
    assert not guard.ok and "ambiguous" in guard.reason


def test_the_manual_prefix_form_is_recognised_by_its_visible_text():
    events = [_exec(f"hookbrake wrap -- {TASK}", "compacted")]
    output, guard = cg.task_output(events, TASK)
    assert guard.ok and output == "compacted"
    assert cg.wrapper_ran(events, TASK).ok
