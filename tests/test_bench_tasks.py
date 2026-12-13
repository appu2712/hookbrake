"""The benchmark task set: real-work categories, negative controls, and scoring nobody has to eyeball."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import bench_tasks, harness  # noqa: E402


def test_the_set_covers_the_section_10_categories():
    cats = bench_tasks.by_category()
    for needed in ("bug fix", "feature", "repo exploration", "refactor", "test debugging",
                   "CI and DevOps", "data processing", "review", "documentation", "negative control"):
        assert needed in cats, needed


def test_negative_controls_include_a_short_output_a_decisive_error_and_a_full_output_task():
    names = {t.name for t in bench_tasks.negative_controls()}
    assert {"short-output", "small-decisive-error", "full-output-required"} <= names


def test_scoring_is_automatic_and_rejects_a_lost_substring():
    t = next(x for x in bench_tasks.TASKS if x.name == "small-decisive-error")
    assert bench_tasks.score(t, 0, "expected 3 got 4") is True
    assert bench_tasks.score(t, 0, "some other output") is False
    assert bench_tasks.score(t, 1, "expected 3 got 4") is False


def test_the_negative_controls_are_unchanged_by_compaction(tmp_path):
    """A control that compaction alters is not a control: the arm must score the same either way."""
    tasks = [t for t in bench_tasks.negative_controls() if t.name in ("short-output", "small-decisive-error")]
    for t in tasks:
        bench_tasks.materialise(t, tmp_path)
    baseline = harness.run_arm(tasks, arm="baseline", wrap=False, cwd=str(tmp_path), session_prefix="b")
    wrapped = harness.run_arm(tasks, arm="wrapped", wrap=True, cwd=str(tmp_path), session_prefix="w")
    assert baseline.succeeded == wrapped.succeeded == len(tasks)
    assert wrapped.chars_emitted <= baseline.chars_emitted * 1.1
