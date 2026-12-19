"""Fifth directive, section 14: the comparison arms, the negative controls and the trial schedule.

The harness must be usable while authenticated execution is unavailable, so these tests hold the arm plan, the
control list and the schedule in place. They do not claim a measurement: an arm run here reports local character
counts with provider usage None, and no test may turn that into a session-level saving.
"""

from __future__ import annotations

import pytest

from hookbrake import harness


def test_every_arm_the_directive_names_exists():
    required = {
        "native", "inert-hooks", "wrapper-no-compaction", "hookbrake", "diagnostic-engine", "template-factoring",
        "selective-retrieval", "repository-intelligence", "execution-efficiency", "adaptive",
    }
    assert required <= set(harness.ARMS), sorted(required - set(harness.ARMS))


def test_native_is_the_only_unwrapped_arm():
    unwrapped = [name for name, spec in harness.ARMS.items() if not spec["wrap"]]
    assert unwrapped == ["native"], unwrapped


def test_an_unknown_arm_is_refused_rather_than_substituted():
    with pytest.raises(ValueError):
        harness.arm_plan(["native", "no-such-arm"])


def test_the_arm_plan_carries_the_settings_that_distinguish_it():
    plan = harness.arm_plan(["native", "adaptive"])
    assert plan[0]["wrap"] is False
    assert plan[1]["wrap"] is True
    assert "dedup" in plan[1]["features"]


def test_negative_controls_are_declared_and_distinct():
    assert len(harness.NEGATIVE_CONTROLS) >= 4
    assert len(set(harness.NEGATIVE_CONTROLS)) == len(harness.NEGATIVE_CONTROLS)


def test_every_task_family_the_directive_names_is_required():
    required = {"debugging", "implementation", "refactoring", "testing", "repository-exploration", "code-review",
                "documentation", "infrastructure", "data-processing"}
    assert required <= set(harness.TASK_FAMILIES)


def test_a_task_list_that_misses_families_is_reported_as_partial():
    tasks = [harness.Task("t1", ["true"], family="testing")]
    missing = harness.missing_task_families(tasks)
    assert "debugging" in missing and "testing" not in missing


def test_the_schedule_is_repeated_and_interleaved():
    tasks = [harness.Task("t1", ["true"], family="testing")]
    schedule = harness.interleaved(tasks, ["native", "adaptive"], repeats=3)
    assert len(schedule) == 6
    rounds = {}
    for round_index, arm, _tasks in schedule:
        rounds.setdefault(round_index, []).append(arm)
    assert all(sorted(v) == ["adaptive", "native"] for v in rounds.values())
    assert [v[0] for v in (rounds[k] for k in sorted(rounds))] == ["native", "adaptive", "native"]


def test_an_arm_with_no_successes_reports_no_rate(tmp_path):
    """0 tokens per successful task would be a false claim; None is the honest answer."""
    tasks = [harness.Task("fails", ["false"], expect_exit=0, family="testing")]
    result = harness.run_arm(tasks, arm="native", wrap=False, cwd=str(tmp_path), session_prefix="h")
    assert result.succeeded == 0
    assert result.tokens_per_successful_task is None
    assert result.provider_usage_tokens is None


def test_each_arm_settings_name_the_switches_it_really_throws():
    native = harness.settings_for_arm("native")
    assert native.wrap is False and native.compact is False and native.config_overrides == {}

    inert = harness.settings_for_arm("inert-hooks")
    assert inert.wrap is True and inert.compact is False and inert.redact is False

    plain = harness.settings_for_arm("wrapper-no-compaction")
    assert plain.wrap is True and plain.compact is False and plain.redact is True

    existing = harness.settings_for_arm("hookbrake")
    assert existing.compact is True and existing.config_overrides == {}

    adaptive = harness.settings_for_arm("adaptive")
    assert adaptive.compact is True
    assert adaptive.config_overrides == {"compact_shapes": True, "session_dedup": True}
    assert set(adaptive.unwired) == {"repoindex", "efficiency"}
    assert "compaction" in adaptive.always_on


def test_the_arms_that_only_pass_through_are_declared_as_such():
    pass_through = [name for name, spec in harness.ARMS.items()
                    if spec["wrap"] and not harness.settings_for_arm(name).compact]
    assert pass_through == ["inert-hooks", "wrapper-no-compaction"]


def test_an_unknown_arm_has_no_settings():
    with pytest.raises(ValueError):
        harness.settings_for_arm("no-such-arm")


def test_run_arm_hands_the_arm_settings_to_the_wrapper(tmp_path):
    seen = {}

    def fake_run(cmd, session_id="", cwd=None, compact=True, redact=True, config=None):
        seen.update(compact=compact, redact=redact, config=config)
        print("ok")
        return 0

    harness.run_arm([harness.Task("t", ["true"], family="testing")], arm="wrapper-no-compaction",
                    wrap=True, cwd=str(tmp_path), session_prefix="h", runner=fake_run,
                    compact=False, redact=True, config="CONFIG")
    assert seen == {"compact": False, "redact": True, "config": "CONFIG"}
