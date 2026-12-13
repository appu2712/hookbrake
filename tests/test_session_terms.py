"""Empirical terms: measured from sessions with a sample size, or unknown. Never a guess with a number on it."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import netbenefit, session_terms  # noqa: E402
from hookbrake.netbenefit import UNKNOWN  # noqa: E402
from hookbrake.session_terms import SessionObservation, estimate  # noqa: E402


def _obs(i, pointer=True, calls=0, chars=0, turns=0):
    return SessionObservation(f"s{i}", pointer, calls, chars, turns)


def test_too_few_sessions_yields_unknown_not_a_small_number():
    terms = estimate([_obs(0, calls=1, chars=4000), _obs(1)])
    assert all(not t.known for t in terms)
    assert all(t.method == "unknown" for t in terms)
    assert "at least 5" in terms[0].note


def test_measured_probability_and_cost_from_enough_sessions():
    obs = [_obs(0, calls=1, chars=8000, turns=1), _obs(1), _obs(2, calls=1, chars=8000, turns=1),
           _obs(3), _obs(4), _obs(5, pointer=False)]
    terms = {t.name: t for t in estimate(obs)}
    assert terms["retrieval_probability"].value == round(2 / 5, 4)   # five pointer sessions, two retrievals
    assert terms["retrieval_tokens"].value == 2000.0                 # 8000 chars at 4 chars/token
    assert terms["extra_tool_calls"].value == round(2 / 5, 4)
    assert terms["retrieval_probability"].sample_size == 5
    assert terms["retrieval_probability"].method == "empirical"


def test_no_retrievals_means_zero_probability_not_unknown():
    terms = {t.name: t for t in estimate([_obs(i) for i in range(6)])}
    assert terms["retrieval_probability"].value == 0.0
    assert terms["retrieval_tokens"].value is UNKNOWN      # nothing to average, and zero would be a claim


def test_controller_inputs_keep_polling_unknown_and_name_the_sample():
    terms = estimate([_obs(i, calls=1, chars=4000, turns=1) for i in range(6)])
    kwargs, notes = session_terms.controller_inputs(terms)
    assert kwargs["polling"] is UNKNOWN
    assert any("6 sessions" in n for n in notes)


def test_empirical_terms_alone_do_not_admit_a_candidate():
    """With polling unknown the controller must still reject: the empirical terms do not make it live."""
    terms = estimate([_obs(i, calls=1, chars=4000, turns=1) for i in range(6)])
    kwargs, _ = session_terms.controller_inputs(terms)
    d = netbenefit.decide(original_tokens=40_000, optimized_tokens=8_000,
                          recovery=netbenefit.Recovery(0.0, 0, 0.0, 0),
                          estimation_uncertainty=0.5, information_loss=False, calibration="heuristic-wide",
                          fresh_cached_split="known", host_capability=0, **kwargs)
    assert d.admitted is False
    assert "polling" in d.reason
