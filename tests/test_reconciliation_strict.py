"""Sixth directive: a missing provider figure must fail loudly, never count as a zero difference."""

from __future__ import annotations

import pytest

from hookbrake import reconcile
from hookbrake.usage import Usage


def _usage(**kw):
    base = dict(fresh_input=100, cache_read=50, cache_write=5, output=20)
    base.update(kw)
    return Usage(**base)


def test_a_matching_provider_figure_reconciles():
    report = reconcile.reconcile(_usage(), _usage(), session_id="s1", source="provider report")
    assert report.reconciled
    assert report.not_comparable == []


def test_a_missing_provider_figure_is_not_a_zero_difference():
    provider = Usage()  # no provider figure at all, which is what an unwired collector produces
    report = reconcile.reconcile(_usage(), provider, session_id="s1", source="none")
    assert not report.reconciled
    assert report.not_comparable, "an absent figure must be reported as not comparable"
    assert "unknown is not a zero difference" in report.notes


def test_strict_mode_raises_instead_of_returning_a_silent_report():
    with pytest.raises(reconcile.ProviderUsageMissing):
        reconcile.reconcile(_usage(), Usage(), session_id="s1", source="none", strict=True)


def test_strict_mode_accepts_a_complete_reconciliation():
    report = reconcile.reconcile(_usage(), _usage(), session_id="s1", source="provider report", strict=True)
    assert report.reconciled


def test_a_differing_figure_is_reported_with_its_signed_delta():
    provider = _usage(fresh_input=90)
    report = reconcile.reconcile(_usage(), provider, session_id="s1", source="provider report")
    assert not report.reconciled
    diff = next(f for f in report.fields if f.field == "fresh_input")
    assert diff.status == "different" and diff.delta == 10
