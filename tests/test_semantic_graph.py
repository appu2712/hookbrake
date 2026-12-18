"""The semantic information graph: built from the artifact index, bounded, deterministic, with a real consumer.

The consumer is `hookbrake graph`, which answers the question nothing else in the product answers: which other stored
outputs in this session are talking about the same failing thing. Tests cover the graph's shape, its bounds, its
determinism, and that it leaks no local path.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import graph as g  # noqa: E402
from hookbrake.artifacts import index_artifact  # noqa: E402
from hookbrake.parsers.events import DiagnosticEvent, Location  # noqa: E402


def _ev(identity: str, path: str = "tests/test_a.py", line: int = 42) -> DiagnosticEvent:
    """A fixed event, so these tests do not depend on the parser's state in the wider suite."""
    return DiagnosticEvent(tool="pytest", phase="test", identity=identity, status="fail", message="assert 6 == 7",
                           expected="6", actual="7", location=Location(path=path, line=line))

_HEAD = """============================= test session starts ==============================
collected 2 items
=================================== FAILURES ===================================
"""
_TAIL = """=========================== short test summary info ============================
========================= 1 failed, 1 passed in 0.12s =========================
"""
_REAL = (ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt").read_text(encoding='utf-8')
#: Two stored outputs that share a failing identity: the same log, and the same log with one line changed.
FAIL_A = _REAL
FAIL_B = _REAL.replace("test session starts", "test session starts (re-run)")
CLEAN = "all good\nnothing failed here\n"


def _store(tmp_path: Path) -> Path:
    """Two artifacts sharing one failing identity, plus one that shares nothing.

    The store is a subdirectory, not `tmp_path` itself: the index lives beside the artifacts directory, so pointing at
    `tmp_path` would put the index in the shared per-session pytest root and read other tests' artifacts.
    """
    store = tmp_path / "artifacts"
    store.mkdir()
    for handle, text, cmd in (("hb-aaaaaaaaaaaa", FAIL_A, "pytest -q"),
                              ("hb-bbbbbbbbbbbb", FAIL_B, "pytest -q"),
                              ("hb-cccccccccccc", CLEAN, "echo ok")):
        p = store / (handle[3:] + ".log")
        p.write_text(text, encoding="utf-8")
        events = ((_ev("test_one"),) if handle.startswith("hb-aa") else
                  ((_ev("test_one"), _ev("test_two")) if handle.startswith("hb-bb") else ()))
        index_artifact(store, handle, p, text, session_id="s1", command=cmd, events=events)
    return store


def test_the_graph_has_the_nodes_and_edges_it_promises(tmp_path):
    gr = g.build(_store(tmp_path))
    kinds = gr.summary()["nodes"]
    assert kinds.get("artifact") == 3
    # Event nodes are keyed by identity and location, so two artifacts carrying the same failing test share one node
    # rather than creating two: that is the point of the key.
    assert kinds.get("event", 0) >= 1
    assert gr.summary()["edges"].get("contains", 0) >= 2
    # No file nodes on this payload: the parser extracted no location for its events, and the graph carries only what
    # was actually extracted. `test_a_log_whose_events_carry_a_location_gets_file_nodes` covers the other case.
    assert gr.summary()["edges"].get("shares", 0) >= 1, "the two artifacts sharing a failing identity must be linked"


def test_the_consumer_answers_which_artifacts_share_a_failing_identity(tmp_path):
    gr = g.build(_store(tmp_path))
    sib = gr.siblings("hb-aaaaaaaaaaaa")
    assert [h for h, _n in sib] == ["hb-bbbbbbbbbbbb"]
    assert sib[0][1] >= 1
    assert gr.siblings("hb-cccccccccccc") == [], "an artifact with no failing ids shares nothing"


def test_the_description_names_the_handle_and_the_sibling(tmp_path):
    gr = g.build(_store(tmp_path))
    text = g.describe(gr, "hb-aaaaaaaaaaaa")
    assert "hb-bbbbbbbbbbbb" in text
    assert "3 stored outputs" in text


def test_the_build_is_deterministic(tmp_path):
    store = _store(tmp_path)
    a = g.build(store)
    b = g.build(store)
    assert [e for e in a.edges] == [e for e in b.edges]
    assert sorted(a.nodes) == sorted(b.nodes)


def test_the_graph_is_bounded_and_says_so(tmp_path):
    store = _store(tmp_path)
    gr = g.build(store, limit_artifacts=1)
    assert gr.artifacts == 1
    assert gr.truncated is True


def test_a_missing_index_yields_an_empty_graph_not_an_error(tmp_path):
    gr = g.build(tmp_path / "nothing-here")
    assert gr.artifacts == 0 and gr.nodes == {}
    assert "0 stored outputs" in g.describe(gr)


def test_no_local_path_reaches_the_graph(tmp_path):
    store = _store(tmp_path)
    gr = g.build(store)
    blob = " ".join([n.label for n in gr.nodes.values()])
    assert str(tmp_path) not in blob, "the graph must carry handles and stored-text labels, not the store's path"


def test_a_log_whose_events_carry_a_location_gets_file_nodes(tmp_path):
    text = (ROOT / "tests" / "fixtures" / "long_traceback.txt").read_text(encoding='utf-8')
    p = tmp_path / "trace.log"
    p.write_text(text, encoding="utf-8")
    index_artifact(tmp_path, "hb-dddddddddddd", p, text, session_id="s1", command="pytest",
                   events=(_ev("trace_fail", "app/pipeline.py", 12),))
    gr = g.build(tmp_path)
    kinds = gr.summary()["nodes"]
    assert kinds.get("event", 0) >= 1
    assert kinds.get("file", 0) >= 1, "an event with a location must produce a file node"
    assert gr.summary()["edges"].get("at", 0) >= 1
