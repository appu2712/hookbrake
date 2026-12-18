"""Archival harness entry points must not reach a host: only the durable gate may dispatch.

These scripts were written before the ledger existed. They are kept for their fixtures and their recorded evidence, but
each live function now refuses before it can build a command, so no second ungated path to a provider survives.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "src"))

from hookbrake.pilot import Blocked  # noqa: E402


@pytest.fixture
def no_host(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("a legacy entry point tried to spawn a process")
    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)


def test_canary_host_runner_refuses(no_host):
    import p13_canary
    with pytest.raises(Blocked, match="archival harness"):
        p13_canary.run_host(Path("/bin/true"), ROOT, "prompt")


def test_multistep_live_run_refuses(no_host):
    import p13_multistep as ms
    from hookbrake import bench_multi
    task = bench_multi.task_by_name("multi-build-log")
    with pytest.raises(Blocked, match="archival harness"):
        ms.run_one(task, "A", ROOT)


def test_canary_pair_live_runs_refuse(no_host):
    import p13_multistep_canary as canary
    with pytest.raises(Blocked, match="archival harness"):
        canary.run_multi("multi-build-log", "A")
    with pytest.raises(Blocked, match="archival harness"):
        canary.run_small("A")


def test_dry_run_paths_still_plan_without_a_host(no_host, capsys, tmp_path):
    import p13_multistep as ms
    from hookbrake import bench_multi
    tasks = [bench_multi.task_by_name("multi-build-log")]
    assert ms.dry_run(tasks, 1, 1000) == 0
    out = capsys.readouterr().out
    assert "multi-build-log" in out and "estimate_total" in out
    import p13_canary
    assert p13_canary.main(["--host", "/bin/true", "--out", str(tmp_path / "runs"), "--dry-run"]) == 0
    rows = [json.loads(line) for line in (tmp_path / "runs" / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows and all(r["tokens"] is None for r in rows)
