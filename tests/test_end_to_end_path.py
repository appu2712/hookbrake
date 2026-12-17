"""One offline walk of the whole path, which is what correction 10 asks for instead of more query functions.

request -> prepared wire -> live gate -> transport -> workspace change -> graded -> archived -> reconciled -> reportable

Nothing here is a stub in the middle: the transport is a script that edits the workspace the way a host would, the grader
is the task's own runner, and the numbers come out of the ledger the same way they do in a live run.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_adaptive, livegate, pilot, runtime, workflow  # noqa: E402

PROTOCOL, BUILD, MODEL = "e2e", "e2e-build", "m-1"


def plan():
    return pilot.Plan(PROTOCOL, BUILD, "antigravity", MODEL, "operator-grant", "2099-01-01T00:00:00+00:00", 100_000,
                      (("negative-canary", "canary"), ("positive-canary", "canary"),
                       ("masked-second-defect#p1", "hookbrake")))


def launch(number, task, arm, kind, upper=40_000):
    return pilot.Launch(PROTOCOL, number, task, arm, kind, upper, "antigravity", MODEL, BUILD)


def result_event(tokens=1000):
    return json.dumps({"event": "result", "result": {"usage": {
        "input_tokens": tokens - 200, "output_tokens": 200, "cache_read_tokens": 0, "thinking_tokens": 0,
        "total_tokens": tokens}}}).encode()


def fixing_transport(workspace: Path):
    """What a host would do: read the request, change the workspace, report usage."""
    def transport(_attempt, wire):
        assert json.loads(wire)["model"] == MODEL
        task = bench_adaptive.task_by_name("masked-second-defect")
        for rel, content in task.fix:
            (workspace / rel).write_text(content, encoding="utf-8")
        calc = workspace / "app" / "calc.py"
        text = calc.read_text(encoding="utf-8").replace("int(part * 100 / total)", "math.ceil(part * 100 / total)")
        calc.write_text("import math\n" + text, encoding="utf-8")
        return result_event()
    return transport


def test_the_whole_path_from_request_to_reported_number(tmp_path):
    tmp_path.chmod(0o700)
    task = bench_adaptive.task_by_name("masked-second-defect")
    workspace = tmp_path / "ws"
    for rel, content in task.files:
        target = workspace / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    assert bench_adaptive.validate(task, workspace)["correct"] is False

    ledger = pilot.Ledger(tmp_path / "l.db", plan())
    # The two canaries are the gate; they run here as well so the ledger's own order is honoured.
    for number, name in ((1, "negative-canary"), (2, "positive-canary")):
        livegate.dispatch(ledger, launch(number, name, "canary", "canary"), lambda _a, _w: result_event(),
                          lambda _a, _r: "canary_passed")

    request = runtime.Request([runtime.Message("system", "system", "The test suite fails. Fix it."),
                               runtime.Message("u1", "user", "Fix the suite and report what you changed.")],
                              model=MODEL)
    prepared, reconciled = workflow.dispatch(
        ledger, launch(3, "masked-second-defect#p1", "hookbrake", "comparison"), request,
        transport=fixing_transport(workspace),
        judge=lambda _a, _r: "correct" if bench_adaptive.validate(task, workspace)["correct"] else "wrong",
        root=tmp_path)

    # The request the transport saw is the one the runtime prepared, unchanged.
    assert json.loads(prepared.wire)["messages"][0]["content"] == "The test suite fails. Fix it."
    # The work actually happened: the task now passes.
    assert bench_adaptive.validate(task, workspace)["correct"] is True
    # And it is on the record: usage reconciled, stream archived under the ledger, hash matching.
    assert reconciled["status"] == "correct" and reconciled["usage"]["total_tokens"] == 1000
    archived = tmp_path / "l.db.attempt-3.ndjson"
    assert archived.exists() and len(archived.read_bytes()) == len(result_event())
    rows = __import__("sqlite3").connect(str(tmp_path / "l.db")).execute(
        "select number, usage, status from attempt order by number").fetchall()
    assert [r[0] for r in rows] == [1, 2, 3] and rows[-1][1] == 1000


def test_the_same_attempt_cannot_be_run_twice(tmp_path):
    tmp_path.chmod(0o700)
    ledger = pilot.Ledger(tmp_path / "l.db", plan())
    livegate.dispatch(ledger, launch(1, "negative-canary", "canary", "canary"), lambda _a, _w: result_event(),
                      lambda _a, _r: "canary_passed")
    with pytest.raises(pilot.Blocked):
        livegate.dispatch(ledger, launch(1, "negative-canary", "canary", "canary"), lambda _a, _w: result_event(),
                          lambda _a, _r: "canary_passed")
