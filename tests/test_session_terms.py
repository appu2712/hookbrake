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
    assert "at least 3" in terms[0].note


def test_measured_probability_and_cost_from_enough_sessions():
    obs = [_obs(0, calls=1, chars=8000, turns=1), _obs(1), _obs(2, calls=1, chars=8000, turns=1),
           _obs(3), _obs(4), _obs(5, pointer=False)]
    terms = {t.name: t for t in estimate(obs)}
    assert terms["retrieval_probability"].value == round(2 / 5, 4)   # five pointer sessions, two retrievals
    assert terms["retrieval_tokens"].value == 2000.0                 # 8000 chars at 4 chars/token
    assert terms["extra_tool_calls"].value == round(2 / 5, 4)
    assert terms["retrieval_probability"].sample_size == 5
    assert terms["retrieval_probability"].method == "empirical-wide"  # small n, labelled as such
    assert terms["retrieval_probability"].lower < 0.4 < terms["retrieval_probability"].upper


def test_no_retrievals_means_zero_probability_not_unknown():
    terms = {t.name: t for t in estimate([_obs(i) for i in range(6)])}
    assert terms["retrieval_probability"].value == 0.0
    assert terms["retrieval_tokens"].value is UNKNOWN      # nothing to average, and zero would be a claim


def test_controller_inputs_keep_polling_unknown_and_name_the_sample():
    terms = estimate([_obs(i, calls=1, chars=4000, turns=1) for i in range(6)])
    kwargs, notes = session_terms.controller_inputs(terms)
    assert kwargs["polling"] is UNKNOWN
    assert any("6 sessions" in n for n in notes)


def test_ten_sessions_report_a_wide_interval_rather_than_silence():
    """A small sample must say something, clearly labelled, not wait for hundreds."""
    terms = {t.name: t for t in estimate([_obs(i, calls=1 if i < 4 else 0, chars=8000 if i < 4 else 0)
                                          for i in range(10)])}
    p = terms["retrieval_probability"]
    assert p.known and p.sample_size == 10
    assert p.method == "empirical-wide"
    assert p.lower <= p.value <= p.upper
    assert p.upper - p.lower > 0.2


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


# ------------------------------------------------ the recordings the estimator needs
def _wrapper_run(tmp_path, raw):
    import io
    import os
    from unittest import mock
    from hookbrake import wrapper
    from hookbrake.config import HookBrakeConfig
    payload = tmp_path / "log.txt"
    payload.write_text(raw)
    script = tmp_path / "emit.py"
    script.write_text(f"import pathlib,sys\nsys.stdout.write(pathlib.Path({str(payload)!r}).read_text(encoding="utf-8"))\n")
    cfg = HookBrakeConfig(home_dir=tmp_path / "hb")
    cfg.compact_threshold_chars = 2_000
    cfg.digest_min_chars = 0
    cfg.prefetch_definitions = False
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold"}):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", io.StringIO()):
            wrapper.run_wrapped_command([sys.executable, str(script)], session_id="s", cwd=str(tmp_path), config=cfg)
    return out.getvalue(), cfg


def test_pointer_event_is_written_when_a_pointer_was_emitted(tmp_path):
    import sqlite3
    raw = "".join(f"tests/test_mod.py::{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(400))
    out, cfg = _wrapper_run(tmp_path, raw)
    with sqlite3.connect(str(cfg.db_path)) as conn:
        rows = conn.execute("SELECT decision, reason FROM metrics WHERE event_type='pointer_emitted'").fetchall()
    assert rows, "no pointer event recorded"


def test_retrieval_command_is_recorded_as_an_artifact_retrieval(tmp_path):
    import sqlite3
    from hookbrake.adapters import HarnessType
    from hookbrake.circuit_breaker import check_loop_breaker
    from hookbrake.config import HookBrakeConfig
    from hookbrake.state import StateStore
    from hookbrake.wrapper import HookEvent

    store = StateStore(tmp_path / "s.db")
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s1", tool_name="Bash",
                   tool_input={"command": "sed -n '1,50p' .hookbrake/artifacts/abc123.log"}, cwd=str(tmp_path))
    check_loop_breaker(ev, store, HookBrakeConfig())
    with sqlite3.connect(str(tmp_path / "s.db")) as conn:
        rows = conn.execute("SELECT decision FROM metrics WHERE event_type='artifact_retrieval'").fetchall()
    assert rows == [("allowed",)]


def test_observations_can_be_built_from_the_recorded_events(tmp_path):
    import sqlite3
    from hookbrake.state import StateStore

    store = StateStore(tmp_path / "m.db")
    for i in range(6):
        store.record_metric(session_id=f"s{i}", event_type="pointer_emitted", decision="accepted",
                            reason=f"call_id={i}")
    store.record_metric(session_id="s0", event_type="artifact_retrieval", decision="allowed", reason="sed")
    with sqlite3.connect(str(tmp_path / "m.db")) as conn:
        rows = conn.execute("SELECT session_id, event_type, decision FROM metrics").fetchall()
    obs = session_terms.observations_from_metrics(rows)
    terms = {t.name: t for t in estimate(obs)}
    assert terms["retrieval_probability"].value == round(1 / 6, 4)
    assert terms["retrieval_probability"].sample_size == 6
