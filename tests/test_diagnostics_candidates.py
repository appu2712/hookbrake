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
