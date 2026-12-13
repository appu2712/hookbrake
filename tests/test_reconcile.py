"""Reconciliation: equal, different, and the third case that must never be reported as equal."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import reconcile as rec  # noqa: E402
from hookbrake.usage import Usage  # noqa: E402


def _u(**kw):
    kw.setdefault("coverage", "complete")
    kw.setdefault("source", "log")
    return Usage(**kw)


def test_matching_totals_reconcile():
    a = _u(fresh_input=10, cache_read=900, cache_write=90, output=50)
    r = rec.reconcile(a, a, session_id="s1", source="wrapper session s1, transcript read")
    assert r.reconciled is True
    assert r.differences == [] and r.not_comparable == []


def test_a_difference_is_reported_with_its_delta():
    collector = _u(fresh_input=10, cache_read=900, cache_write=90, output=50)
    provider = _u(fresh_input=10, cache_read=900, cache_write=90, output=150)
    r = rec.reconcile(collector, provider, session_id="s1", source="wrapper session s1")
    assert r.reconciled is False
    assert [(f.field, f.delta) for f in r.differences] == [("output", -100)]
    assert "output" in r.notes


def test_an_unknown_field_is_not_comparable_and_not_a_zero_difference():
    collector = _u(fresh_input=10, cache_read=900, cache_write=None, output=50)
    provider = _u(fresh_input=10, cache_read=900, cache_write=0, output=50)
    r = rec.reconcile(collector, provider, session_id="s1", source="wrapper session s1")
    assert r.reconciled is False                      # a missing field is not agreement
    assert [f.field for f in r.not_comparable] == ["cache_write"]
    assert "unknown is not a zero difference" in r.notes


def test_the_report_records_which_session_and_source_it_came_from():
    a = _u(fresh_input=1, cache_read=0, cache_write=0, output=1)
    r = rec.reconcile(a, a, session_id="abc", source="wrapper session abc, transcript read")
    assert r.session_id == "abc" and "wrapper session abc" in r.source
