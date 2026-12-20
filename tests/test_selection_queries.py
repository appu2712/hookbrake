"""P06.6: the five selection queries, and the uncertainty each one is required to state."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import graph as g  # noqa: E402
from hookbrake import selection as sel  # noqa: E402
from hookbrake import session_dedup as sd  # noqa: E402


def _graph() -> g.Graph:
    graph = g.Graph(artifacts=2)
    for node in (
        g.Node("artifact:hb-aaaa1111", "artifact", "hb-aaaa1111"),
        g.Node("artifact:hb-bbbb2222", "artifact", "hb-bbbb2222"),
        g.Node("event:tests/test_x.py::test_a@tests/test_x.py", "event", "tests/test_x.py::test_a@tests/test_x.py"),
        g.Node("event:tests/test_x.py::test_b@tests/test_x.py", "event", "tests/test_x.py::test_b@tests/test_x.py"),
        g.Node("file:tests/test_x.py", "file", "tests/test_x.py"),
        g.Node("file:tests/fixtures/data.json", "file", "tests/fixtures/data.json"),
    ):
        graph.nodes[node.id] = node
    graph.edges += [
        g.Edge("artifact:hb-aaaa1111", "event:tests/test_x.py::test_a@tests/test_x.py", "contains"),
        g.Edge("artifact:hb-bbbb2222", "event:tests/test_x.py::test_a@tests/test_x.py", "contains"),
        g.Edge("artifact:hb-bbbb2222", "event:tests/test_x.py::test_b@tests/test_x.py", "contains"),
        g.Edge("event:tests/test_x.py::test_a@tests/test_x.py", "file:tests/test_x.py", "at"),
        g.Edge("event:tests/test_x.py::test_b@tests/test_x.py", "file:tests/fixtures/data.json", "at"),
    ]
    return graph


def test_which_file_an_error_points_at_carries_its_evidence():
    answer = sel.files_for_error(_graph(), "test_a")
    assert answer.items == ("tests/test_x.py",)
    assert answer.certainty == sel.EXACT
    assert answer.evidence and "at->" in answer.evidence[0]


def test_an_identity_nothing_stored_is_unknown_not_absent():
    answer = sel.files_for_error(_graph(), "test_zzz")
    assert answer.empty and answer.certainty == sel.UNKNOWN
    assert "not a source index" in answer.note
    assert "native-retrieval" in answer.permitted


def test_stale_evidence_is_a_path_match_and_says_so():
    answer = sel.stale_evidence(_graph(), ["tests/test_x.py"])
    assert "hb-aaaa1111" in answer.items and "hb-bbbb2222" in answer.items
    assert answer.certainty == sel.PARTIAL
    assert "not a content comparison" in answer.note


def test_nothing_changed_means_nothing_stale():
    answer = sel.stale_evidence(_graph(), [])
    assert answer.empty and answer.certainty == sel.UNKNOWN


def test_relevant_artifacts_are_ranked_and_not_called_task_relevant():
    answer = sel.relevant_artifacts(_graph(), "test_a")
    assert set(answer.items) == {"hb-aaaa1111", "hb-bbbb2222"}
    assert "not by task relevance" in answer.note


def test_delivered_and_available_separates_the_available_from_the_unknown(tmp_path):
    store = sd.SessionStore(tmp_path / "d.json")
    store.record("hb-s-1", "x" * 100, availability=sd.AVAILABLE, availability_basis=sd.BASIS_HOST,
                 recovery="hb-aaaa1111")
    store.record("hb-s-1", "y" * 50)
    answer = sel.delivered_and_available(store, "hb-s-1")
    assert len(answer.items) == 1 and "recover with hb-aaaa1111" in answer.items[0]
    assert answer.certainty == sel.PARTIAL
    assert "unknown" in answer.note


def test_a_session_with_no_records_answers_unknown(tmp_path):
    answer = sel.delivered_and_available(sd.SessionStore(tmp_path / "d.json"), "hb-s-2")
    assert answer.empty and answer.certainty == sel.UNKNOWN


def test_missing_or_unknown_reports_gaps_and_never_claims_a_requirement_is_met(tmp_path):
    store = sd.SessionStore(tmp_path / "d.json")
    store.record("hb-s-1", "z" * 10)  # unknown availability
    answer = sel.missing_or_unknown(_graph(), store, "hb-s-1", mandatory=("R1: keep every FAILED line",))
    assert any("R1" in item for item in answer.items)
    assert any("availability" in item for item in answer.items)
    assert answer.certainty == sel.UNKNOWN
    assert "absence of evidence is not evidence of absence" in answer.note


def test_an_empty_graph_says_it_can_answer_nothing():
    answer = sel.missing_or_unknown(g.Graph(), None, "", mandatory=())
    assert any("no stored artifacts" in item for item in answer.items)
    assert answer.certainty == sel.UNKNOWN


def test_a_truncated_graph_is_declared_not_hidden():
    graph = _graph()
    graph.truncated = True
    answer = sel.missing_or_unknown(graph, None, "", mandatory=())
    assert any("truncated" in item for item in answer.items)
