"""The freeze names what would run, and the drift check refuses to pretend nothing moved."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_adaptive, freeze  # noqa: E402
from hookbrake.pilot import Blocked  # noqa: E402

TOOLS = ["run_command", "read_file", "write_file"]


def captured(**over):
    kwargs = dict(commit="abc123", host="antigravity", host_version="1.6.0", model="m-1",
                  model_source="pinned-by-argument", tasks=bench_adaptive.TASKS,
                  grading_source=(ROOT / "src" / "hookbrake" / "bench_adaptive.py").read_text(encoding="utf-8"),
                  methodology="three pairs per task, native then hookbrake, graded by the task's own runner",
                  tool_inventory=TOOLS)
    kwargs.update(over)
    return freeze.capture(**kwargs)


def test_a_complete_freeze_captures_every_field_the_precondition_names():
    f = captured()
    assert f.commit == "abc123" and f.host_version == "1.6.0" and f.model_source == "pinned-by-argument"
    assert set(f.fixtures) == {t.name for t in bench_adaptive.TASKS}
    assert f.tool_inventory == tuple(sorted(TOOLS))
    assert f.as_dict()["methodology"].startswith("three pairs")


def test_an_incomplete_freeze_is_refused():
    with pytest.raises(Blocked):
        freeze.Freeze(commit="", host="h", host_version="1", model="m", model_source="observed", fixtures={},
                      grading_sha="x", methodology="y")
    with pytest.raises(Blocked):
        freeze.Freeze(commit="c", host="h", host_version="1", model="m", model_source="assumed", fixtures={},
                      grading_sha="x", methodology="y")


def test_an_unchanged_world_is_not_drift():
    assert freeze.drift(captured(), captured()) == []
    freeze.require_unchanged(captured(), captured())


def test_every_field_that_matters_names_itself_when_it_moves():
    frozen = captured()
    for field_name, changed in (("commit", {"commit": "def456"}), ("host_version", {"host_version": "1.6.1"}),
                                ("model", {"model": "m-2"}), ("model_source", {"model_source": "observed"}),
                                ("grading_source", {"grading_source": "different grading"}),
                                ("methodology", {"methodology": "two pairs"}),
                                ("tool_inventory", {"tool_inventory": ["run_command"]})):
        moved = freeze.drift(frozen, captured(**changed))
        assert moved, field_name
    with pytest.raises(Blocked):
        freeze.require_unchanged(frozen, captured(model="m-2"))


def test_a_changed_fixture_is_caught_per_task():
    frozen = captured()
    original = bench_adaptive.TASKS[0]
    mutated = type(original)(**{**original.__dict__, "files": original.files + (("extra.py", "x = 1\n"),)})
    current = captured(tasks=[mutated] + list(bench_adaptive.TASKS[1:]))
    moved = freeze.drift(frozen, current)
    assert [m["field"] for m in moved] == [f"fixture:{original.name}"]
