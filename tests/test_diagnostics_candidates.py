"""The candidate list a PostToolUse path will hand to the independent verifier (supervisor item 2, part one).

The helper is landed and covered before the execution paths are switched to it, because switching them changes pinned
output across the wrap and hook goldens and that needs its own reviewed pass rather than a mass update.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import candidate as cand  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
LOG = (FIXTURES / "noisy_pytest_1fail59pass.txt").read_text(encoding="utf-8")


def test_the_events_renderer_is_offered_and_verified():
    items = cand.diagnostics_candidates(LOG)
    assert [i.name for i in items] == ["diagnostics-events"]
    assert items[0].preservation == cand.DIAGNOSTIC
    check = cand.verify(items[0], LOG)
    assert check.ok, check.note


def test_the_index_is_not_offered_and_the_reason_is_recorded():
    names = [i.name for i in cand.diagnostics_candidates(LOG)]
    assert "diagnostics-indexed" not in names
    doc = (ROOT / "docs" / "audit" / "preservation-levels.md").read_text(encoding="utf-8")
    assert "not enabled" in doc and "2,746" in doc, "the recorded loss must stay in the preservation table"


def test_a_payload_with_no_diagnostics_contributes_nothing():
    assert cand.diagnostics_candidates('{"a": 1}') == []
    assert cand.diagnostics_candidates("") == []


def test_the_compacted_candidate_is_included_once():
    items = cand.post_tool_candidates(LOG, "digest", LOG[:1000], cand.LOSSY)
    assert [i.name for i in items][0] == "digest"
    assert sum(1 for i in items if i.name == "diagnostics-events") == 1


def test_a_selection_prefers_the_verified_event_renderer_when_it_is_smaller():
    items = cand.post_tool_candidates(LOG, "digest", LOG[:2000], cand.LOSSY)
    sel = cand.select(LOG, items, original=LOG)
    assert sel.name == "diagnostics-events", (sel.name, sel.rejected)
    assert len(sel.payload) < 2000


def test_an_events_candidate_that_loses_a_fact_is_rejected():
    bad = cand.Candidate("diagnostics-events", "no facts at all", 15, cand.DIAGNOSTIC)
    sel = cand.select(LOG, [bad], original=LOG)
    assert sel.name == "baseline"
    assert any(r.get("verification") for r in sel.rejected), sel.rejected


# -- the recovery route, reused rather than reinvented -------------------------------------------------------------
def test_the_pointer_is_a_handle_and_never_a_path(tmp_path):
    from hookbrake import compactor

    comp = compactor.compact_output(LOG, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
    items = cand.diagnostics_candidates(LOG, artifact_path=str(comp.artifact_path), handle=comp.handle)
    assert items, "the renderer must be offered when a stored original exists"
    pointer = cand.render_pointer(comp.handle)
    assert comp.handle in pointer
    assert "hookbrake retrieve" in pointer and "--full" in pointer
    assert "/" not in pointer, "a filesystem path in model context is the leak P01 closed"
    assert str(tmp_path) not in items[0].payload


def test_the_pointer_carries_the_bounded_window_and_exact_paging(tmp_path):
    from hookbrake import compactor

    comp = compactor.compact_output(LOG, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
    item = cand.diagnostics_candidates(LOG, artifact_path=str(comp.artifact_path), handle=comp.handle)[0]
    assert "bounded window" in item.payload
    assert "--full for the whole text" in item.payload
    assert "hookbrake retrieve %s" % comp.handle in item.payload
    assert "recover: hookbrake artifact %s" % comp.handle[3:] in item.payload, "the digest's marker form is reused"


def test_the_render_plus_pointer_verifies_through_the_artifact(tmp_path):
    from hookbrake import compactor

    comp = compactor.compact_output(LOG, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
    item = cand.diagnostics_candidates(LOG, artifact_path=str(comp.artifact_path), handle=comp.handle)[0]
    assert item.preservation == cand.ARTIFACT
    check = cand.verify(item, LOG)
    assert check.ok, check.note
    assert len(item.payload) < len(comp.text), "the render must beat the digest it competes with"


def test_without_a_stored_original_the_renderer_is_fact_only():
    item = cand.diagnostics_candidates(LOG)[0]
    assert item.preservation == cand.DIAGNOSTIC and item.artifact_path is None


def test_a_render_that_is_not_smaller_than_the_original_is_not_offered():
    small = "===== test session starts =====\nfailed 1\n"
    assert cand.diagnostics_candidates(small, handle="hb-0123456789ab") == []


def test_the_renderer_wins_on_size_with_the_same_recovery_route(tmp_path):
    from hookbrake import compactor

    comp = compactor.compact_output(LOG, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
    items = cand.post_tool_candidates(LOG, comp.strategy, comp.text, cand.ARTIFACT, str(comp.artifact_path),
                                      True, comp.handle)
    sel = cand.select(LOG, items, original=LOG)
    assert sel.name == "diagnostics-events"
    assert len(sel.payload) < len(comp.text)
    assert comp.handle in sel.payload, "the winning candidate must keep the recovery route"
