"""Per-project token budgets (budgets.py): warn at 80%, block at 100%, fail-safe, cached scans."""

import json
import time
from pathlib import Path

import pytest

from hookbrake.adapters import HookEvent
from hookbrake.budgets import BudgetResult, budgets_active, check_budget, project_token_totals
from hookbrake.config import HookBrakeConfig
from hookbrake.state import StateStore


def _rollout(path: Path, cwd: str, input_tokens: int, output_tokens: int) -> None:
    total = input_tokens + output_tokens
    recs = [
        {"type": "turn_context", "payload": {"cwd": cwd}},
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": input_tokens,
                        "cached_input_tokens": 0,
                        "output_tokens": output_tokens,
                        "reasoning_output_tokens": 0,
                        "total_tokens": total,
                    }
                },
            },
        },
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")


def _cfg(**kw) -> HookBrakeConfig:
    base = dict(project_budget_enabled=True, project_token_budget=100_000)
    base.update(kw)
    return HookBrakeConfig(**base)


def _event(cwd: str) -> HookEvent:
    return HookEvent(harness=None, phase="pre_tool", session_id="s1", tool_name="Bash", tool_input={"command": "ls"}, cwd=cwd)


@pytest.fixture()
def store(tmp_path):
    return StateStore(tmp_path / "home" / "state.db")


def test_off_by_default(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 900_000, 100_000)
    cfg = HookBrakeConfig()  # feature off, budget 0
    assert not budgets_active(cfg)
    res = check_budget(_event("/work/proj"), store, cfg, log_paths=[logs])
    assert res == BudgetResult()


def test_under_budget_quiet(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 40_000, 10_000)  # 50k of 100k
    res = check_budget(_event("/work/proj"), store, _cfg(), log_paths=[logs])
    assert res == BudgetResult()


def test_warn_at_eighty_percent(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 70_000, 15_000)  # 85k of 100k
    res = check_budget(_event("/work/proj"), store, _cfg(), log_paths=[logs])
    assert not res.deny
    assert "Budget nearly reached" in res.warn
    assert "85,000 of 100,000" in res.warn


def test_block_at_cap_unless_warn_only(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 110_000, 5_000)  # 115k of 100k
    res = check_budget(_event("/work/proj"), store, _cfg(project_budget_warn_only=False), log_paths=[logs])
    assert res.deny
    assert "Budget reached" in res.reason
    res2 = check_budget(_event("/work/proj"), store, _cfg(project_budget_warn_only=True), log_paths=[logs])
    assert not res2.deny
    assert "warn-only" in res2.warn


def test_other_project_not_counted(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/other", 500_000, 50_000)
    res = check_budget(_event("/work/proj"), store, _cfg(), log_paths=[logs])
    assert res == BudgetResult()


def test_totals_accumulate_across_sessions(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 40_000, 5_000)
    _rollout(logs / "nested" / "r2.jsonl", "/work/proj", 40_000, 6_000)  # 91k total
    res = check_budget(_event("/work/proj"), store, _cfg(), log_paths=[logs])
    assert "91,000 of 100,000" in res.warn


def test_scan_cache_reused(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 30_000, 5_000)
    from hookbrake.project_report import project_identity

    ident = project_identity("/work/proj")
    first = project_token_totals(store, 120, [logs])
    assert first == {ident: {"tokens": 35_000, "coverage": "complete"}}
    # Logs vanish: a fresh scan would find nothing, but the cache answers.
    (logs / "r1.jsonl").unlink()
    second = project_token_totals(store, 120, [logs])
    assert second == {ident: {"tokens": 35_000, "coverage": "complete"}}


def test_stale_cache_rescanned(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 30_000, 5_000)
    project_token_totals(store, 120, [logs])
    cache = store.db_path.parent / "budget-cache.json"
    blob = json.loads(cache.read_text(encoding='utf-8'))
    blob["ts"] = time.time() - 10_000  # force stale
    cache.write_text(json.dumps(blob))
    _rollout(logs / "r2.jsonl", "/work/proj", 10_000, 0)
    from hookbrake.project_report import project_identity

    assert project_token_totals(store, 120, [logs]) == {
        project_identity("/work/proj"): {"tokens": 45_000, "coverage": "complete"}}


def test_garbage_logs_fail_safe(store, tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "junk.jsonl").write_text("not json\n{broken\n", encoding="utf-8")
    res = check_budget(_event("/work/proj"), store, _cfg(), log_paths=[logs])
    assert res == BudgetResult()


def test_missing_cwd_skips(store, tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 500_000, 50_000)
    res = check_budget(HookEvent(harness=None, phase="pre_tool", session_id="s1", tool_name="Bash", tool_input={}, cwd=""), store, _cfg(), log_paths=[logs])
    assert res == BudgetResult()


def test_none_store_skips(tmp_path):
    logs = tmp_path / "logs"
    _rollout(logs / "r1.jsonl", "/work/proj", 500_000, 50_000)
    res = check_budget(_event("/work/proj"), None, _cfg(), log_paths=[logs])
    assert res == BudgetResult()


def test_hook_path_budget_deny(tmp_path, monkeypatch):
    """End-to-end through the plain hook path: budget reached + warn_only off -> deny."""
    import json, subprocess, os, sys
    home = tmp_path / "home"
    work = tmp_path / "proj"
    work.mkdir()
    (home).mkdir()
    (home / "config.toml").write_text(
        "project_budget_enabled = true\nproject_token_budget = 1\nproject_budget_warn_only = false\n"
    )
    # seed the budget cache (current shape: canonical identity key, parser version, a real timestamp)
    from hookbrake.project_report import project_identity
    from hookbrake.budgets import CACHE_PARSER_VERSION

    (home / "budget-cache.json").write_text(json.dumps({
        "ts": time.time(), "parser_version": CACHE_PARSER_VERSION,
        "projects": {project_identity(str(work)): {"tokens": 10, "coverage": "complete"}},
    }))
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    env["HOOKBRAKE_HOME"] = str(home)
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "ls"},
        "session_id": "s-bud",
        "cwd": str(work),
    }
    r = subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
        input=json.dumps(event), capture_output=True, text=True, env=env,
    )
    assert r.returncode == 2, r.stderr[-300:]
    assert "budget" in (r.stdout + r.stderr).lower()
