"""The stage-1 canary harness: its scope, its cap, and its refusal to invent a usage number."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import p13_canary as canary  # noqa: E402


def test_the_stage_is_exactly_five_tasks_and_two_arms():
    assert canary.TASKS == ("debug-large-test-log", "explore-build-log", "small-decisive-error", "short-output",
                            "full-output-required")
    assert canary.ARMS == ("native", "inert"), "stage 1 is native against inert and nothing else"
    assert len(canary.TASKS) * len(canary.ARMS) == 10


def test_three_of_the_five_tasks_are_negative_controls():
    controls = [canary.task_by_name(n) for n in canary.TASKS if canary.task_by_name(n).negative_control]
    assert len(controls) == 3


def test_usage_is_summed_from_the_hosts_own_events():
    events = [{"usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}},
              {"usage": {"input_tokens": 50, "output_tokens": 10, "total_tokens": 60}}]
    assert canary.usage_from_events(events) == {"input_tokens": 150, "output_tokens": 30, "total_tokens": 180}


def test_no_usage_means_unmeasured_never_zero():
    assert canary.usage_from_events([{"type": "message"}]) is None
    assert canary.usage_from_events([]) is None


def test_a_dry_run_spends_nothing_and_still_writes_the_ten_rows(tmp_path):
    code = canary.main(["--host", str(tmp_path / "codex-that-does-not-exist"), "--out", str(tmp_path / "out"),
                        "--dry-run"])
    assert code == 0
    rows = [json.loads(line) for line in (tmp_path / "out" / "runs.jsonl").read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 10
    assert all(r["tokens"] is None for r in rows), "a dry run must not claim a token figure"
    assert all("no host call" in r["note"] for r in rows)


def test_the_cap_is_a_stop_not_a_target():
    assert canary.CAP_TOKENS == 750_000
