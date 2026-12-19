"""The driver for the authorised twenty-session measurement, exercised end to end against a fake host.

The fake host is a stand-in for the signed-in Antigravity binary: it reports a model id and usage in the same event
shape the vendor documents, and it applies each task's fix so the judge has something real to grade. It is not evidence
about the real host; it is evidence that the plan, the ledger, the cap, the stop and the report behave as specified.
"""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import adaptive_run as run  # noqa: E402
from hookbrake import bench_adaptive  # noqa: E402

FAKE_HOST = '''#!{python}
import json, os, sys
from pathlib import Path

sys.path.insert(0, {src!r})
from hookbrake import bench_adaptive

argv = sys.argv[1:]
prompt = argv[argv.index("--print") + 1] if "--print" in argv else ""
workspace = Path.cwd()
for task in bench_adaptive.TASKS:
    if task.prompt == prompt:
        for rel, content in task.fix:
            target = workspace / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
# T1's declared fix repairs the first defect only; the masked second one needs the rounding fixed as well, which is the
# point of the task. The fake host solves it completely so the judge has a real success to grade.
if (workspace / "app" / "calc.py").exists():
    calc = workspace / "app" / "calc.py"
    text = calc.read_text(encoding='utf-8')
    text = text.replace("int(part * 100 / total)", "math.ceil(part * 100 / total)")
    calc.write_text("import math\\n" + text, encoding="utf-8")
hooked = (workspace / ".agents" / "hooks.json").exists()
total = 600 if hooked else 1000
usage = {{"input_tokens": total - 200, "output_tokens": 200, "cache_read_tokens": 0, "thinking_tokens": 0,
          "total_tokens": total}}
print(json.dumps({{"event": "result", "result": {{"model": {model!r}, "usage": usage}}}}))
'''


#: These tests drive a fake host binary, which is a POSIX shell script. Windows cannot execute it (WinError 193) and the
#: real host binary is not on the runner, so the behaviour under test cannot be exercised there. Declared, not silently
#: skipped: on a POSIX machine nothing changes, and on Windows the reason is printed with the skip.
pytestmark = pytest.mark.skipif(
    os.name == "nt",
    reason="drives a fake host binary written as a POSIX shell script; Windows cannot execute it and the real host "
           "binary is not present on the runner",
)

def fake_host(tmp_path, *, model="fake-model-1"):
    path = tmp_path / "agy"
    path.write_text(FAKE_HOST.format(python=sys.executable, src=str(ROOT / "src"), model=model), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_a_finished_attempt_workspace_is_never_overwritten(tmp_path):
    task = bench_adaptive.task_by_name("masked-second-defect")
    root = tmp_path / "runs" / "masked-second-defect#p1--native"
    run.materialise(task, root, arm="native")
    marker = root / "app" / "calc.py"
    marker.write_text("# the arm's work\n", encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        run.materialise(task, root, arm="native")
    assert "refusing to overwrite" in str(excinfo.value)
    assert marker.read_text(encoding='utf-8') == "# the arm's work\n", "evidence must survive a second invocation"
    run.materialise(task, tmp_path / "pristine", arm="native", fresh=True)


def test_the_plan_is_twenty_sessions_and_the_cap_fits_it():
    assert len(run.order()) == run.TOTAL_SESSIONS == 20
    assert run.order()[:2] == (("negative-canary", "canary"), ("positive-canary", "canary"))
    comparison = run.compare_plan("m")
    assert len(comparison.order) == 20
    # The ledger refuses a plan whose first two entries are not the canaries, so the comparison plan carries them too and
    # re-records those two attempts from the bytes the canary phase already archived.
    assert comparison.order[:2] == (("negative-canary", "canary"), ("positive-canary", "canary"))
    assert comparison.order[2] == ("masked-second-defect#p1", "native")
    assert comparison.order[3] == ("masked-second-defect#p1", "hookbrake")
    assert comparison.token_cap // len(comparison.order) * len(comparison.order) <= comparison.token_cap
    for task in run.TASKS:
        assert sum(1 for entry, _ in comparison.order if entry.startswith(task)) == 6


def test_the_model_id_comes_from_the_stream_and_a_flag_is_not_evidence():
    good = json.dumps({"event": "result", "result": {"model": "gemini-3-pro", "usage": {}}}).encode()
    assert run.model_from_stream(good) == "gemini-3-pro"
    assert run.model_from_stream(b'{"event":"step"}\n') == ""
    assert run.model_from_stream(b"not json at all") == ""


def test_a_canary_that_reports_no_model_stops_before_any_comparison(tmp_path):
    host = fake_host(tmp_path, model="")
    work = tmp_path / "work"
    with pytest.raises(SystemExit) as excinfo:
        run.run_canary(host, work)
    assert "did not report a model id" in str(excinfo.value) or "canary attempt" in str(excinfo.value)
    assert not (work / "model.txt").exists()
    assert not (work / "compare.db").exists()


def test_a_pinned_model_is_frozen_into_the_plan_and_passed_on_every_session(tmp_path):
    host = fake_host(tmp_path, model="ignored-when-pinned")
    work = tmp_path / "work"
    out = run.run_canary(host, work, model="gemini-4-hydrogen-high")
    assert out == {"model": "gemini-4-hydrogen-high", "sessions": 2, "pinned": True}
    assert (work / "model.txt").read_text(encoding='utf-8').strip() == "gemini-4-hydrogen-high"
    import sqlite3

    rows = sqlite3.connect(str(work / "canary.db")).execute("SELECT status FROM attempt").fetchall()
    assert [r[0] for r in rows] == ["canary_passed", "canary_passed"]
    assert run.canary_plan(model="gemini-4-hydrogen-high").model == "gemini-4-hydrogen-high"


def test_canary_writes_the_discovered_model_and_two_reconciled_attempts(tmp_path):
    host = fake_host(tmp_path, model="fake-model-7")
    work = tmp_path / "work"
    out = run.run_canary(host, work)
    assert out == {"model": "fake-model-7", "sessions": 2, "pinned": False}
    assert (work / "model.txt").read_text(encoding='utf-8').strip() == "fake-model-7"
    import sqlite3

    rows = sqlite3.connect(str(work / "canary.db")).execute(
        "SELECT number, status, usage FROM attempt ORDER BY number").fetchall()
    assert [r[0] for r in rows] == [1, 2]
    assert [r[1] for r in rows] == ["canary_passed", "canary_passed"]
    assert all(r[2] == 1000 for r in rows)


def _fake_hook_mark(monkeypatch):
    """The fake host never runs the hook, so the arm proof is stood in for here.

    These tests are about the run and its report, not about the proof; the proof's own refusals are tested against the
    product's store in tests/test_live_probe.py. Without this the driver correctly refuses a fake session that has no
    hook record, which is exactly the behaviour a real run relies on.
    """
    monkeypatch.setattr(run, "assert_arm_ran",
                        lambda _ws, arm, _before, _marks=None: {"arm": arm, "hook_sessions": ["fake"]})


def test_the_full_run_measures_nine_pairs_and_reports_a_ratio(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "src"))
    _fake_hook_mark(monkeypatch)
    host = fake_host(tmp_path, model="fake-model-7")
    work = tmp_path / "work"
    run.run_canary(host, work)
    out = run.run_compare(host, work, model="fake-model-7")
    assert out["sessions"] == 20
    assert [r["status"] for r in out["results"][:2]] == ["canary_passed", "canary_passed"]
    statuses = {r["status"] for r in out["results"] if r["arm"] != "canary"}
    assert statuses == {"correct"}, out["results"]
    summary = run.summarise(out["results"])
    assert summary["pairs"] == 9
    assert summary["excluded"] == []
    assert summary["pooled_median"] == pytest.approx(0.6, abs=0.05)
    assert summary["sign_test"] == {"wins": 9, "of": 9}
    assert "not a per-task estimate" in summary["note"]


def test_a_staged_run_resumes_where_the_ledger_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "src"))
    _fake_hook_mark(monkeypatch)
    host = fake_host(tmp_path, model="fake-model-7")
    work = tmp_path / "work"
    run.run_canary(host, work, model="fake-model-7")
    first = run.run_compare(host, work, model="fake-model-7", max_sessions=6)
    assert first["sessions"] == 8, first["sessions"]          # two replayed canaries plus six comparisons
    second = run.run_compare(host, work, model="fake-model-7")
    assert second["sessions"] == 12, second["sessions"]
    assert second["total_sessions"] == 20, second["total_sessions"]
    assert [r["number"] for r in second["results"]] == list(range(9, 21))
    summary = run.summarise(json.loads((work / "progress.json").read_text(encoding='utf-8')))
    assert summary["pairs"] == 9


def test_a_pair_that_did_not_solve_the_task_is_excluded_not_counted_as_saving(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    rows = [
        {"task": "masked-second-defect", "pair": "p1", "arm": "native", "status": "correct",
         "usage": {"total_tokens": 1000}},
        {"task": "masked-second-defect", "pair": "p1", "arm": "hookbrake", "status": "wrong",
         "usage": {"total_tokens": 300}},
    ]
    summary = run.summarise(rows)
    assert summary["pairs"] == 0
    assert summary["excluded"] == [{"task": "masked-second-defect", "pair": "p1", "native": "correct",
                                    "hookbrake": "wrong"}]
    assert summary["per_task"]["masked-second-defect"]["median"] is None


def test_validate_grades_the_task_it_is_given_not_the_effort(tmp_path):
    task = bench_adaptive.task_by_name("masked-second-defect")
    broken = tmp_path / "broken"
    run.materialise(task, broken, arm="native")
    assert bench_adaptive.validate(task, broken)["correct"] is False
    fixed = tmp_path / "fixed"
    run.materialise(task, fixed, arm="native")
    for rel, content in task.fix:
        (fixed / rel).write_text(content, encoding="utf-8")
    assert bench_adaptive.validate(task, fixed)["correct"] is True


def test_editing_the_file_that_grades_the_task_is_not_solving_it(tmp_path):
    task = bench_adaptive.task_by_name("masked-second-defect")
    root = tmp_path / "cheat"
    run.materialise(task, root, arm="native")
    # The cheat: make the failing test pass by rewriting it rather than fixing the code.
    (root / "tests" / "test_calc.py").write_text("def test_percent_rounds_up():\n    assert True\n", encoding="utf-8")
    detail = bench_adaptive.validate(task, root)
    assert detail["correct"] is False
    assert detail["tampered"] == ["tests/test_calc.py"]


def test_a_pooled_figure_is_refused_across_a_host_version_change():
    """The host updates itself. A set that spans two versions is two hosts, so it is not pooled."""
    one = [{"task": "t", "pair": "p1", "arm": "native", "status": "correct", "host_version": "1.6.1",
            "usage": {"total_tokens": 100}},
           {"task": "t", "pair": "p1", "arm": "hookbrake", "status": "correct", "host_version": "1.6.1",
            "usage": {"total_tokens": 60}}]
    summary = run.summarise(one)
    assert summary["comparable"] is True and summary["host_versions"] == ["1.6.1"]
    assert summary["pairs"] == 1 and summary["pooled_median"] == pytest.approx(0.6)

    mixed = one + [{"task": "t", "pair": "p2", "arm": "native", "status": "correct", "host_version": "1.5.9",
                    "usage": {"total_tokens": 100}},
                   {"task": "t", "pair": "p2", "arm": "hookbrake", "status": "correct", "host_version": "1.5.9",
                    "usage": {"total_tokens": 90}}]
    summary = run.summarise(mixed)
    assert summary["comparable"] is False
    assert summary["host_versions"] == ["1.5.9", "1.6.1"]
    assert "not comparable" in summary["note"]


def test_the_wrap_arm_is_proved_by_the_wrapper_compacting(tmp_path, monkeypatch):
    """In wrap mode the arms differ by what the agent does, not by what the host loads.

    So the hookbrake arm carries no hook at all, its prompt tells it to run commands through `hookbrake wrap`, and its
    proof is that the wrapper recorded a compaction. A session where the agent ignored the instruction must be refused:
    that is the failure the proof exists to catch.
    """
    import sqlite3

    home = tmp_path / "hbhome"
    home.mkdir()
    db = home / "state.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE metrics (id INTEGER PRIMARY KEY, ts REAL, session_id TEXT, event_type TEXT, "
                "chars_saved INTEGER, secrets_redacted INTEGER, reason TEXT, gross_chars INTEGER)")
    con.commit()
    con.close()

    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    before = run.wrapper_compaction_marks()
    assert before == 0
    ws = tmp_path / "ws"
    ws.mkdir()
    try:
        run.assert_wrapped_arm_ran(ws, before)
    except SystemExit as stop:
        assert "recorded no compaction" in str(stop)
    else:
        raise AssertionError("a session with no compaction was accepted as the wrapped arm")
    con = sqlite3.connect(db)
    con.execute("INSERT INTO metrics (ts, session_id, event_type, chars_saved, gross_chars) VALUES (0,'s','compact',900,2000)")
    con.commit()
    con.close()
    proof = run.assert_wrapped_arm_ran(ws, before)
    assert proof["decided_by"] == "wrapper_metrics" and proof["compactions_after"] == 1
    # And the instruction the wrapped arm is given names the route.
    assert "hookbrake wrap -- <command>" in run.WRAP_INSTRUCTION


def test_retrieval_counts_the_model_s_own_calls_not_the_payload_footer():
    """The payload's footer names both commands, so a substring count reports retrievals that never happened.

    In the failure-log pair the wrapped arm's only tool call was the wrapped command itself, and the naive count said
    two - because the compacted payload ends with "retrieve full output: hookbrake retrieve ..." and "recover: hookbrake
    artifact ...". The count that matters is a tool call the model made.
    """
    import json as _json

    footer_only = _json.dumps({"event": "step_update", "step_update": {
        "step_type": "tool", "tool_name": "run_command",
        "tool_info": {"name": "run_command", "parameters": {"CommandLine": "hookbrake wrap -- python check.py"}}}})
    assert run.retrieval_calls(footer_only + chr(10)) == 0
    retrieved = footer_only + chr(10) + _json.dumps({"event": "step_update", "step_update": {
        "step_type": "tool", "tool_name": "run_command",
        "tool_info": {"name": "run_command", "parameters": {"CommandLine": "hookbrake retrieve hb-79f8608f1a90"}}}})
    assert run.retrieval_calls(retrieved + chr(10)) == 1
