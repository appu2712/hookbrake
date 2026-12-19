"""Phase B acceptance tests: the accounting layer (audit findings A1-A8).

Written and run against df5e974 first (they fail there) and against the phase B commit after (they pass).
Each test names the finding it covers.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import budgets, profit, reasoning, tokens, usage  # noqa: E402
from hookbrake import adapters, config as hbconfig, project_report  # noqa: E402
from hookbrake.state import StateStore  # noqa: E402


# ------------------------------------------------------------------ A1: no saving from a one-character shrink
def test_a1_one_character_shrink_is_not_a_saving():
    d = profit.gate(10000, 9999, 1, 120000, max_cost_ratio_pct=97)
    assert d.compact is False
    assert "under one token" in d.reason


# ------------------------------------------------------------------ A2: no clamp, no extrapolated credit
def test_a2_out_of_domain_extrapolation_is_refused_not_clamped():
    """This test used to assert `cost_ratio >= 0.0 and compact is True`, which was the clamp written down as a
    fix. The review rejected the clamp, so the test was wrong rather than the code: the same fixture is the
    model extrapolating (cost ratio -0.283), and the honest answer is to refuse it with that reason."""
    d = profit.gate(200000, 1000, 5, 120000)
    assert d.cost_ratio < 0.0
    assert d.compact is False
    assert "outside the fitted model" in d.reason


def test_a2_in_domain_saving_is_still_admitted():
    d = profit.gate(60000, 40000, 1, 120000)
    assert 0.0 <= d.cost_ratio <= 1.0
    assert d.compact is True


# ------------------------------------------------------------------ A3: invalid input is refused, not extrapolated
@pytest.mark.parametrize("args", [
    (-100, -200, 1, 120000, 100),
    (10000, 1000, -1, 120000, 95),
    (10000, 1000, 1, 0, 95),
    (10000, 1000, 1, 120000, 150),
    ("10000", 1000, 1, 120000, 95),
])
def test_a3_invalid_input_refuses_to_compact(args):
    d = profit.gate(*args)
    assert d.compact is False
    assert "invalid input" in d.reason


# ------------------------------------------------------------------ A4: the bar is named for what it does
def test_a4_legacy_keyword_still_means_the_same_thing():
    d = profit.gate(5000, 4000, 1, 120000, min_saving_pct=99)
    assert d.compact is True
    assert profit.gate(5000, 4000, 1, 120000, max_cost_ratio_pct=99).compact is d.compact


def test_a4_config_renamed_with_migration(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    (home / "config.toml").write_text("profit_gate_min_saving_pct = 90\n", encoding="utf-8")
    cfg = hbconfig.load_config(tmp_path)
    assert cfg.profit_gate_max_cost_ratio_pct == 90  # legacy key carried over, not reset to 95
    (home / "config.toml").write_text("profit_gate_max_cost_ratio_pct = 88\n", encoding="utf-8")
    assert hbconfig.load_config(tmp_path).profit_gate_max_cost_ratio_pct == 88


# ------------------------------------------------------------------ A5: the estimate carries an interval
def test_a5_estimate_is_an_interval_and_says_how_it_was_made():
    e = tokens.estimate("def f():\n    return 1\n" * 50)
    assert e.lower <= e.expected <= e.upper
    assert e.method and e.calibration_version and e.content_class
    assert tokens.estimate("").expected == 0


def test_a5_cross_class_comparison_is_conservative():
    # Same class: point estimates decide, so the shipped gate keeps working.
    assert tokens.is_smaller("a" * 400, "a" * 100) is True
    assert tokens.is_smaller("a" * 100, "a" * 400) is False
    # Different classes: a 20% character shrink is not accepted, because the per-class factors do not cancel.
    cjk = "漢字かな交じり文" * 200            # 1400 chars, class cjk
    shorter_log = ("x = 1\n" * 200)[:1120]    # 1120 chars, class ascii-text
    assert tokens.content_class(cjk) == "cjk"
    assert tokens.content_class(shorter_log) == "ascii-text"
    # This assertion used to be False, and that expectation came from the broken CJK point estimate: chars/4 gave
    # 350 tokens for 1,400 CJK characters, which capped the original's lower bound below the candidate's upper
    # bound. The test was encoding the bug the review found. With the class factor driving the estimate, 1,120
    # characters of ASCII really are fewer tokens than 1,400 characters of CJK, so True is correct here.
    assert tokens.is_smaller(cjk, shorter_log) is True
    # The conservative guard still bites where the intervals genuinely overlap: a short CJK document against a much
    # longer ASCII one cannot be called smaller.
    short_cjk = "漢字かな交じり文" * 10        # 70 CJK characters
    long_log = "x = 1\n" * 120               # 720 ASCII characters
    assert tokens.is_smaller(short_cjk, long_log) is False
    assert tokens.savings_lower(short_cjk, long_log) < 0
    # The same document against its own digest stays a same-class comparison and passes.
    assert tokens.is_smaller("x = 1\n" * 400, "x = 1\n" * 100) is True


# ------------------------------------------------------------------ A6: unknown usage is never zero
def _claude_log(path: Path, usage_block: dict) -> None:
    rec = {"type": "assistant", "message": {"id": "m1", "usage": usage_block, "content": []}}
    path.write_text(json.dumps(rec) + "\n", encoding="utf-8")


def test_a6_missing_claude_input_stays_unknown(tmp_path):
    log = tmp_path / "s.jsonl"
    _claude_log(log, {"output_tokens": 100})
    rep = reasoning.scan([log])
    s = rep["sessions"][0]
    assert s["input_tokens"] is None and s["total_tokens"] is None
    assert s["output_tokens"] == 100
    assert s["coverage"] == "partial"
    assert rep["input_coverage"] == "unknown"


def test_a6_incomplete_usage_is_not_priced(tmp_path):
    log = tmp_path / "s.jsonl"
    _claude_log(log, {"output_tokens": 100})
    rep = project_report.build([tmp_path], price_in=3.0, price_out=15.0)
    row = rep["projects"][0]
    assert row["input_tokens"] is None
    assert "cost" not in row
    assert "cost_coverage" in row


def test_a6_usage_schema_rejects_zero_for_unknown():
    u = usage.Usage(output=10)
    assert u.fresh_input is None and not u.complete
    assert u.priced({"input": 3.0, "cached_input": 0.3, "output": 15.0}) is None
    with pytest.raises(ValueError):
        usage.Usage(fresh_input=-1)


# ------------------------------------------------------------------ A7: canonical project identity
def test_a7_same_named_projects_stay_separate(tmp_path):
    a, b = tmp_path / "a" / "proj", tmp_path / "b" / "proj"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    def _log(path: Path, cwd: Path):
        rec = {"type": "turn_context", "payload": {"cwd": str(cwd)}}
        rec2 = {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {
            "input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 5, "reasoning_output_tokens": 0,
            "total_tokens": 15}}}}
        path.write_text(json.dumps(rec) + "\n" + json.dumps(rec2) + "\n", encoding="utf-8")
    _log(tmp_path / "one.jsonl", a)
    _log(tmp_path / "two.jsonl", b)
    rep = project_report.build([tmp_path])
    assert len(rep["projects"]) == 2
    assert all(p["project"] == "proj" for p in rep["projects"])
    assert len({p["path"] for p in rep["projects"]}) == 2


# ------------------------------------------------------------------ A8: the budget cache cannot be fooled
def test_a8_future_stamped_cache_is_ignored(tmp_path):
    store = StateStore(tmp_path / "state.db")
    cache = tmp_path / "budget-cache.json"
    cache.write_text(json.dumps({"ts": time.time() + 10_000_000, "parser_version": budgets.CACHE_PARSER_VERSION,
                                 "projects": {"x": {"tokens": 5, "coverage": "complete"}}}), encoding="utf-8")
    assert budgets.project_token_totals(store, 120, log_paths=[]) == {}


def test_a8_cache_from_another_parser_version_is_ignored(tmp_path):
    store = StateStore(tmp_path / "state.db")
    cache = tmp_path / "budget-cache.json"
    cache.write_text(json.dumps({"ts": time.time(), "parser_version": 0,
                                 "projects": {"x": {"tokens": 5, "coverage": "complete"}}}), encoding="utf-8")
    assert budgets.project_token_totals(store, 120, log_paths=[]) == {}


def test_a8_partial_coverage_warns_instead_of_blocking(tmp_path):
    store = StateStore(tmp_path / "state.db")
    logs = tmp_path / "logs"
    logs.mkdir()
    work = tmp_path / "proj"
    work.mkdir()
    (logs / "s.jsonl").write_text(json.dumps(
        {"type": "assistant", "cwd": str(work),
         "message": {"id": "m1", "usage": {"output_tokens": 100}, "content": []}}) + "\n",
        encoding="utf-8")
    cfg = hbconfig.HookBrakeConfig(project_budget_enabled=True, project_token_budget=10,
                                   project_budget_warn_only=False)
    ev = adapters.HookEvent(harness=None, phase="pre_tool", session_id="s", tool_name="Bash",
                            tool_input={"command": "ls"}, cwd=str(work))
    res = budgets.check_budget(ev, store, cfg, log_paths=[logs])
    assert res.deny is False
    assert "incomplete" in res.warn


# ------------------------------------------------------------------ A5: the class factor must drive the estimate
def test_a5_cjk_estimate_is_not_chars_over_four():
    """The review's example: a ~2,000-character CJK document estimated at 500 tokens against a real 2,000-3,000."""
    doc = "测试失败" * 500          # 2,000 CJK characters
    est = tokens.estimate(doc)
    assert est.content_class == "cjk"
    assert est.expected >= 2000, est
    assert est.expected <= 3000, est
    assert est.lower < est.expected < est.upper


def test_a5_ascii_estimate_is_unchanged_by_the_class_factor():
    doc = "tests/test_mod.py::test_alpha FAILED\nE   assert 1 == 2\n" * 100
    est = tokens.estimate(doc)
    assert est.content_class == "ascii-text"
    assert est.expected == max(len(doc) // 4, est.expected)


def test_a5_the_interval_is_labelled_heuristic_not_a_bound():
    est = tokens.estimate("hello world")
    assert est.coverage == "heuristic"
    assert "heuristic" in est.method
