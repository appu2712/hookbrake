"""The indexed candidate, and a decline reason that cannot confuse a refusal with a small saving.

The indexed payload is a pointer: the model reads names and places, and every fact stays reachable through a handle
that was checked against the stored original. Its saving is a cut in what the model reads, not in what it can still
reach, so its ratio is never comparable with a verbatim render's ratio and its facts are never reported as verified.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from hookbrake import artifacts, controller as ctl, coverage, diagnostics

FIX = Path(__file__).resolve().parent / "fixtures"


def _text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_the_indexed_candidate_is_in_the_strategy_list_and_ranks_last():
    names = [s.name for s in ctl.STRATEGIES]
    assert "diagnostics-indexed" in names
    assert names[-1] == "diagnostics-indexed", "a tie must go to the render that shows the facts"


def test_the_controller_chooses_the_index_and_the_payload_names_its_route(tmp_path):
    text = _text("holdout8/pytest_tracebacks.txt")
    out = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert out.action == "choose" and out.strategy == "diagnostics-indexed"
    assert "index of" in out.payload and "hookbrake retrieve " in out.payload
    assert any("index" in r for r in out.reasons), out.reasons
    # Never claimed as fact-verified: the facts are reachable, not shown.
    chosen = [c for c in out.candidates if c["strategy"] == "diagnostics-indexed"][0]
    assert chosen["facts_verified"] is None
    assert chosen["route"] == "index-with-route"


def test_an_index_without_a_handle_is_refused_by_the_loss_definition():
    """A raw index says "retrieve by identity" and names nothing. That is a description of a mechanism, not a route."""
    text = _text("holdout8/pytest_tracebacks.txt")
    raw = dict(diagnostics.candidates(text))["diagnostics-indexed"]
    cov = coverage.extraction_coverage(text, raw)
    assert not cov.ok, "an index that names no handle must not be treated as disclosed"


def test_the_strict_standard_refuses_an_index(tmp_path):
    text = _text("holdout8/pytest_tracebacks.txt")
    out = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="facts-preserved")
    assert out.action == "decline", out.reasons


def test_a_refusal_is_never_reported_as_a_gain_floor_miss(tmp_path, monkeypatch):
    text = _text("holdout8/jest_failures.txt")

    real = ctl._build

    def lossy(name, original, artifacts_dir, threshold_chars, shapes=False):
        # Every mechanism that could build something produces a payload that drops facts, so the refusal is total.
        if name == "diagnostics-events":
            return "nothing useful here\n", None, "diagnostic-facts"
        if name == "diagnostics-indexed":
            return "an index with no handle\n", None, "index"
        return real(name, original, artifacts_dir, threshold_chars, shapes)

    monkeypatch.setattr(ctl, "_build", lossy)
    out = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert out.action == "decline"
    assert out.reasons[0].startswith("every_candidate_was_refused"), out.reasons


def test_a_saving_below_the_floor_is_reported_as_such(tmp_path):
    text = _text("holdout8/pytest_tracebacks.txt")
    out = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count",
                     min_save_chars=100000)
    assert out.action == "decline"
    assert out.reasons[0] == "no_candidate_clears_the_gain_floor", out.reasons


def test_a_dense_log_where_every_line_matters(tmp_path):
    """What the controller actually does when every line is a fact.

    It does not go quiet, and it does not index: the index of a dense log is a pointer to itself, so the index loses on
    size, and the compactor offers a stated-omission payload instead. The cut is disclosed and recoverable, not silent -
    but the controller has no notion of "this log is dense, so leave it alone", and that is a policy question for the
    user rather than a defect in the gate.
    """
    lines = []
    for i in range(120):
        lines.append("src/module_%d.py:%d: error: undefined reference to symbol_%d" % (i, i + 1, i))
    dense = "\n".join(lines) + "\n"
    out = ctl.decide(dense, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    index = [c for c in out.candidates if c["strategy"] == "diagnostics-indexed"]
    if index:
        assert index[0]["chars"] > 0.5 * len(dense), "an index of a dense log is not a saving"
    assert out.action == "choose", out.reasons
    # Whatever is chosen must say what it left out and how to get it back; nothing may be dropped silently.
    assert ("left out" in out.payload or "index of" in out.payload), out.payload[:400]


def test_the_payload_names_a_bounded_read_and_one_really_is_bounded(tmp_path):
    """The route must cost one event, not the whole original: that difference is the whole net figure."""
    text = _text("holdout9/pytest_tracebacks.txt")
    out = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert out.strategy == "diagnostics-indexed"
    assert "hookbrake retrieve " in out.payload and "--event " in out.payload, out.payload
    chosen = [c for c in out.candidates if c["strategy"] == "diagnostics-indexed"][0]
    block = artifacts.retrieve(tmp_path, chosen["handle"], mode="event",
                               event_id="test_parse_window", context=3)
    assert len(block) < len(text), "one retrieval must be smaller than the original"
    assert len(out.payload) + len(block) < len(text), "the net must be positive on a file the index was chosen for"


def test_an_index_with_no_bounded_route_is_refused(tmp_path, monkeypatch):
    """If the artifact cannot be indexed, one retrieval costs the whole original, and the candidate is refused."""
    monkeypatch.setattr(ctl.artifacts, "index_artifact", lambda *a, **k: None)
    text = _text("holdout9/pytest_tracebacks.txt")
    out = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert out.strategy != "diagnostics-indexed"
    refused = [r for r in out.rejected if r["strategy"] == "diagnostics-indexed"]
    assert refused and "bounded" in refused[0]["why"], out.rejected
