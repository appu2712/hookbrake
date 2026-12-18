"""Net-benefit controller: conservative bound, recovery cost, and unknown that is not zero.

The controller replaces the fitted cost-ratio gate whose zero was accepted as a saving (finding A2). These tests
pin the properties the review asked for: the lower bound on benefit is compared with the upper bound on cost, a
recovery cost can flip a profitable-looking candidate, and an unbounded term rejects the candidate rather than
defaulting to zero.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import netbenefit  # noqa: E402
from hookbrake.netbenefit import UNKNOWN, Recovery, decide  # noqa: E402


def _bounded(**over):
    """Every sign-bearing term known, so a decision is actually taken."""
    kw = dict(
        recovery=Recovery(0.0, 0, 0.0, 0),
        exposures=1,
        exposures_measured=False,
        estimation_uncertainty=0.5,
        information_loss=False,
        extra_model_calls=0,
        extra_tool_calls=0,
        polling=0,
        fresh_cached_split="all fresh",
        host_capability="wrap",
        calibration="heuristic-wide",
    )
    kw.update(over)
    return kw


def test_unknown_terms_reject_instead_of_counting_as_zero():
    d = decide(original_tokens=10_000, optimized_tokens=2_000)
    assert d.admitted is False
    assert "cannot bound" in d.reason or "unknown" in d.reason
    assert d.margin_tokens is None  # no number invented
    assert d.terms["extra_model_calls"] is UNKNOWN


def test_unknown_has_no_truth_value():
    with pytest.raises(TypeError):
        bool(UNKNOWN)


def test_pointer_candidate_is_rejected_when_retrieval_costs_more_than_it_saves():
    """400 tokens saved, a 2,000-token retrieval 30% of the time: a loss, and the case the old gate got wrong."""
    d = decide(original_tokens=10_400, optimized_tokens=10_000,
               **_bounded(recovery=Recovery(0.3, 2_000, 0.0, 0)))
    assert d.admitted is False
    assert d.cost_upper_tokens == pytest.approx(600.0)
    assert d.benefit_lower_tokens == pytest.approx(200.0)
    assert d.margin_tokens < 0
    assert "does not clear" in d.reason


def test_bounded_profitable_candidate_is_admitted():
    d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded())
    assert d.admitted is True
    assert d.benefit_lower_tokens == pytest.approx(16_000.0)
    assert d.margin_tokens > 0


def test_recovery_probability_unknown_rejects_and_names_the_field():
    d = decide(original_tokens=40_000, optimized_tokens=8_000,
               **_bounded(recovery=Recovery(UNKNOWN, 2_000, 0.0, 0)))
    assert d.admitted is False
    assert "retrieval_probability" in d.reason


def test_information_loss_rejects_and_unknown_information_loss_also_rejects():
    assert decide(original_tokens=40_000, optimized_tokens=8_000,
                  **_bounded(information_loss=True)).admitted is False
    assert decide(original_tokens=40_000, optimized_tokens=8_000,
                  **_bounded(information_loss=UNKNOWN)).admitted is False


def test_exposures_default_is_recorded_as_an_assumption():
    d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded())
    assert any("assumption" in a for a in d.assumptions)
    d2 = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded(exposures=3, exposures_measured=True))
    assert d2.assumptions == ()


def test_estimation_uncertainty_must_be_a_bound_not_a_point():
    for bad in (UNKNOWN, 0.0, 1.5, "wide", True):
        d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded(estimation_uncertainty=bad))
        assert d.admitted is False, bad


def test_metadata_overhead_can_flip_a_thin_saving():
    """The fixture was wrong first: a 50-token overhead on a 100-token saving still clears zero at the wide bound,
    and admitting it is correct. The overhead has to reach the whole saving before the candidate stops saving."""
    thin = decide(original_tokens=10_100, optimized_tokens=10_000, **_bounded(metadata_overhead_tokens=100))
    assert thin.admitted is False
    assert "does not save" in thin.reason
    borderline = decide(original_tokens=10_100, optimized_tokens=10_000, **_bounded(metadata_overhead_tokens=50))
    assert borderline.admitted is True


def test_invalid_inputs_are_rejected_with_the_field_named():
    d = decide(original_tokens=-1, optimized_tokens=0, **_bounded())
    assert d.admitted is False and "original_tokens" in d.reason
    d = decide(original_tokens=10_000, optimized_tokens=1_000, **_bounded(exposures=0))
    assert d.admitted is False and "exposures" in d.reason
    d = decide(original_tokens=10_000, optimized_tokens=1_000,
               **_bounded(recovery=Recovery(1.5, 10, 0.0, 0)))
    assert d.admitted is False and "probability" in d.reason


def test_every_spec_term_is_named():
    for term in ("original_tokens", "optimized_tokens", "metadata_overhead_tokens", "exposures",
                 "fresh_cached_split", "recovery_cost", "extra_model_calls", "extra_tool_calls", "polling",
                 "rerun_cost", "information_loss", "estimation_uncertainty", "host_capability"):
        assert term in netbenefit.TERMS
    d = decide(original_tokens=10_000, optimized_tokens=1_000, **_bounded())
    for term in netbenefit.TERMS:
        assert term in d.terms


def test_shadow_pass_records_a_verdict_without_changing_output(tmp_path):
    """The controller runs on the real candidate and records its verdict; what is emitted does not change."""
    import io
    import os
    import sqlite3
    from unittest import mock

    from hookbrake import wrapper
    from hookbrake.config import HookBrakeConfig

    raw = "".join(f"tests/test_mod.py::{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(400))
    payload = tmp_path / "log.txt"
    payload.write_text(raw)
    script = tmp_path / "emit.py"
    script.write_text(f"import pathlib,sys\nsys.stdout.write(pathlib.Path({str(payload)!r}).read_text(encoding="utf-8"))\n")

    def run(shadow: bool):
        cfg = HookBrakeConfig(home_dir=tmp_path / f"hb{int(shadow)}")
        cfg.compact_threshold_chars = 2_000
        cfg.digest_min_chars = 0
        cfg.prefetch_definitions = False
        cfg.profit_gate = True
        cfg.net_benefit_shadow = shadow
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold"}):
            with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", io.StringIO()):
                wrapper.run_wrapped_command([sys.executable, str(script)], session_id="s", cwd=str(tmp_path),
                                            config=cfg)
        return out.getvalue(), cfg

    off, _ = run(False)
    on, cfg = run(True)
    # Only the per-run artifact directory differs; strip it so the comparison is about the payload.
    import re as _re
    _norm = lambda t: _re.sub(r"hb[01]", "hbX", t)
    assert _norm(on) == _norm(off)  # shadow means shadow
    with sqlite3.connect(str(cfg.db_path)) as conn:
        rows = conn.execute("SELECT decision, reason FROM metrics WHERE event_type='netbenefit_shadow'").fetchall()
    assert rows, "no shadow verdict recorded"
    assert rows[-1][0] == "rejected"
    assert "cannot bound" in rows[-1][1] or "unknown" in rows[-1][1]


# ------------------------------------------------ every named term must reject when it is UNKNOWN
# A term that silently acquires a default later is the failure this design exists to prevent, so each one is
# tested on its own rather than through a single representative.
@pytest.mark.parametrize("term, fragment", [
    ("fresh_cached_split", "fresh_cached_split"),
    ("extra_model_calls", "extra_model_calls"),
    ("extra_tool_calls", "extra_tool_calls"),
    ("polling", "polling"),
    ("host_capability", "host_capability"),
    ("information_loss", "information loss"),
    ("calibration", "calibration"),
])
def test_each_unknown_sign_term_rejects_and_is_named(term, fragment):
    d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded(**{term: UNKNOWN}))
    assert d.admitted is False, term
    assert fragment in d.reason, (term, d.reason)


@pytest.mark.parametrize("field", ["retrieval_probability", "retrieval_tokens",
                                   "rerun_probability", "rerun_tokens"])
def test_each_unknown_recovery_field_rejects_and_is_named(field):
    kwargs = dict(retrieval_probability=0.0, retrieval_tokens=0, rerun_probability=0.0, rerun_tokens=0)
    kwargs[field] = UNKNOWN
    d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded(recovery=Recovery(**kwargs)))
    assert d.admitted is False, field
    assert field in d.reason, (field, d.reason)
