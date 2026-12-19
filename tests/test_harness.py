"""Harness: tokens per successful task with failures included, and no invented provider usage."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import harness  # noqa: E402


def _tasks(tmp_path):
    good = tmp_path / "good.txt"
    good.write_text("".join(f"tests/t.py::{i} FAILED\n" for i in range(300)))
    emit = tmp_path / "emit.py"
    emit.write_text(f"import pathlib,sys\nsys.stdout.write(pathlib.Path({str(good)!r}).read_text(encoding='utf-8'))\n")
    boom = tmp_path / "boom.py"
    boom.write_text("import sys\nsys.stderr.write('kaboom\\n')\nsys.exit(3)\n")
    return [
        harness.Task("read-log", [sys.executable, str(emit)], expect_exit=0),
        # The task fails its goal: the command exits 3 where the task expects 0.
        harness.Task("boom", [sys.executable, str(boom)], expect_exit=0),
    ]


def test_failures_stay_in_the_cost_and_a_failed_task_is_not_a_success(tmp_path):
    tasks = _tasks(tmp_path)
    r = harness.run_arm(tasks, arm="baseline", wrap=False, cwd=str(tmp_path), session_prefix="b")
    assert r.tasks == 2 and r.succeeded == 1 and r.failed == 1
    assert r.tokens_per_successful_task is not None
    assert r.provider_usage_tokens is None          # no collector wired, so no claim


def test_an_arm_with_no_successes_has_no_rate(tmp_path):
    tasks = [harness.Task("boom", [sys.executable, "-c", "import sys; sys.exit(3)"], expect_exit=0)]
    r = harness.run_arm(tasks, arm="broken", wrap=False, cwd=str(tmp_path), session_prefix="x")
    assert r.succeeded == 0
    assert r.tokens_per_successful_task is None     # not zero


def test_compare_carries_failures_so_a_cheap_arm_cannot_hide_them(tmp_path):
    tasks = _tasks(tmp_path)
    baseline = harness.run_arm(tasks, arm="baseline", wrap=False, cwd=str(tmp_path), session_prefix="b")
    treatment = harness.run_arm(tasks, arm="wrapped", wrap=True, cwd=str(tmp_path), session_prefix="t")
    c = harness.compare(baseline, treatment)
    assert c["tasks"] == 2
    assert c["baseline_failures"] == c["treatment_failures"] == 1
    assert c["comparable"] is True


def test_one_arm_produces_a_rate_and_a_reconciliation_row(tmp_path):
    """The collector runs in the same arm, so the run yields both a rate and a reconciliation against reported usage."""
    import json
    from hookbrake import usage_collect as uc

    usage = {"input_tokens": 100, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 0,
             "output_tokens": 50}
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(json.dumps({"type": "assistant", "uuid": "u1",
                                      "message": {"id": "m1", "usage": usage}}) + "\n")
    provider = uc.from_claude_usage_block(usage)

    tasks = _tasks(tmp_path)
    r = harness.run_arm(
        tasks, arm="wrapped", wrap=True, cwd=str(tmp_path), session_prefix="t", session_id="sess-1",
        usage_collector=lambda: uc.ingest_claude_transcript(transcript.read_text(encoding='utf-8').splitlines())[0],
        provider_usage=lambda: provider)
    assert r.usage is not None
    assert r.reconciliation is not None
    assert r.reconciliation.reconciled is True
    assert r.provider_usage_tokens == r.usage.total
    assert r.tokens_per_successful_task is not None


def test_a_disagreement_is_recorded_on_the_arm_not_swallowed(tmp_path):
    import json
    from hookbrake import usage_collect as uc
    from hookbrake.usage import Usage

    transcript = tmp_path / "session.jsonl"
    transcript.write_text(json.dumps({"type": "assistant", "uuid": "u1",
                                      "message": {"id": "m1", "usage": {
                                          "input_tokens": 100, "cache_read_input_tokens": 900,
                                          "cache_creation_input_tokens": 0, "output_tokens": 50}}}) + "\n")
    r = harness.run_arm(
        _tasks(tmp_path), arm="wrapped", wrap=True, cwd=str(tmp_path), session_prefix="t",
        usage_collector=lambda: uc.ingest_claude_transcript(transcript.read_text(encoding='utf-8').splitlines())[0],
        provider_usage=lambda: Usage(fresh_input=100, cache_read=900, cache_write=0, output=150,
                                     source="provider", coverage="complete"))
    assert r.reconciliation.reconciled is False
    assert any("reconciliation" in n for n in r.notes)
