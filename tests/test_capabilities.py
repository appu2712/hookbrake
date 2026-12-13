"""Capability matrix and the reconciliation definitions.

Two things are pinned here.

The matrix: a capability missing from a host's hook envelope is not the same as a capability the host lacks, and a
capability nobody has looked at is neither. The tests assert that distinction survives in the data, because the
matrix is the place it has to live if it is not to be re-litigated every phase.

Reconciliation: the check that proves a collector is not the same as reconciling against a bill. On a flat-rate
subscription plan there is no per-token bill to reconcile against, so the definition splits in two and the first one
does not wait for the second.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import capabilities as caps  # noqa: E402
from hookbrake import netbenefit, usage_collect as uc  # noqa: E402
from hookbrake.netbenefit import UNKNOWN  # noqa: E402


def test_every_capability_records_status_version_and_how_it_was_checked():
    for host, entries in caps.MATRIX.items():
        for entry in entries:
            assert entry.status in caps.STATUSES, (host, entry.name)
            assert entry.surface, (host, entry.name)
            assert entry.checked_against, (host, entry.name)
            assert entry.how_checked, (host, entry.name)


def test_absent_on_the_hook_is_not_absent_on_the_host():
    """Codex cannot replace output through its hook, but it can inside wrap; the record keeps both facts."""
    codex = caps.capability("codex", "replace_tool_output")
    assert codex.status == caps.ABSENT
    assert "wrap" in codex.note
    # Cursor's documented hook cannot replace output either, but no other surface has been checked, so it is not
    # recorded as absent from the host.
    cursor = caps.capability("cursor", "replace_tool_output")
    assert cursor.status == caps.NOT_YET_INVESTIGATED
    assert cursor.status != caps.ABSENT


def test_not_yet_investigated_is_unknown_to_the_controller_not_zero():
    assert caps.host_capability_term("claude") == 0          # supported: no extra call needed
    assert caps.host_capability_term("codex") is UNKNOWN     # absent from the hook
    assert caps.host_capability_term("antigravity") is UNKNOWN
    assert caps.status("nonesuch", "replace_tool_output") == caps.NOT_YET_INVESTIGATED


def test_the_term_actually_feeds_the_controller():
    """A supported host can be bounded; an uninvesigated one is rejected with the term named."""
    bounded = netbenefit.decide(
        original_tokens=40_000, optimized_tokens=8_000,
        recovery=netbenefit.Recovery(0.0, 0, 0.0, 0),
        estimation_uncertainty=0.5, information_loss=False, extra_model_calls=0, extra_tool_calls=0, polling=0,
        fresh_cached_split="known", calibration="heuristic-wide",
        host_capability=caps.host_capability_term("claude"))
    assert bounded.admitted is True

    unbounded = netbenefit.decide(
        original_tokens=40_000, optimized_tokens=8_000,
        recovery=netbenefit.Recovery(0.0, 0, 0.0, 0),
        estimation_uncertainty=0.5, information_loss=False, extra_model_calls=0, extra_tool_calls=0, polling=0,
        fresh_cached_split="known", calibration="heuristic-wide",
        host_capability=caps.host_capability_term("codex"))
    assert unbounded.admitted is False
    assert "host_capability" in unbounded.reason


# ------------------------------------------------------------------ the two reconciliations

def test_reconciliation_against_reported_usage_is_a_different_check_from_a_bill():
    """The first is checkable from a transcript; the second needs API-billed usage and stays blocked."""
    defs = uc.RECONCILIATION
    assert set(defs) == {"reported_usage", "bill"}
    assert defs["reported_usage"].status == "checkable"
    assert defs["bill"].status == "blocked"
    assert "flat-rate" in defs["bill"].blocked_by or "subscription" in defs["bill"].blocked_by


def test_a_missing_usage_field_is_unknown_and_the_total_is_visibly_partial():
    """An older transcript without cache_creation_input_tokens must not price the session as if creation were free."""
    import json
    line = json.dumps({"type": "assistant", "uuid": "u1",
                       "message": {"id": "m1", "usage": {"input_tokens": 10,
                                                         "cache_read_input_tokens": 900,
                                                         "output_tokens": 50}}})
    total, _ = uc.ingest_claude_transcript([line])
    assert total.cache_write is None
    assert total.coverage == "partial"
    assert total.priced({"input": 2.0, "cached_input": 0.1, "output": 10.0}) is None
