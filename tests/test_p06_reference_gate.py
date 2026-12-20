"""P06: a reference the model can act on has to be worth acting on, or it must not be emitted.

The pointer trap in a different shape: the model reconstructs what it needs, so a dedup reference that costs a fetch
gives back whatever the reference saved. The gate is the host contract - four promises, all required - and the
conservative default is the original. These tests prove freshness, session scoping and the default.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import session_dedup  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402

SAFE = dict(host_reference_support=True, host_recovery_verified=True,
            host_truncation_tolerant=True, host_retains_delivered=True)
TEXT = "".join(f"tests/test_m.py::test_{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(40))


def _cfg(home, **kw):
    cfg = HookBrakeConfig(home_dir=home)
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


def test_the_default_contract_emits_the_original_every_time(tmp_path):
    cfg = _cfg(tmp_path)
    first, _ = session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
    second, decision = session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
    assert first == TEXT
    assert second == TEXT, "a reference was emitted without a verified host contract"
    assert decision.action == session_dedup.EMIT_ORIGINAL


def test_a_reference_is_emitted_only_when_all_four_host_promises_hold(tmp_path):
    cfg = _cfg(tmp_path, **SAFE)
    session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
    second, decision = session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
    assert second != TEXT, "with a safe contract the repeat should be a reference"
    assert "hookbrake:" in second
    assert decision.action != session_dedup.EMIT_ORIGINAL


def test_one_missing_promise_removes_the_reference(tmp_path):
    for missing in SAFE:
        kw = dict(SAFE)
        kw[missing] = False
        cfg = _cfg(tmp_path / missing, **kw)
        session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
        second, _ = session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
        assert second == TEXT, f"a reference was emitted without {missing}"


def test_changed_content_is_never_referenced(tmp_path):
    cfg = _cfg(tmp_path, **SAFE)
    session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
    changed = TEXT.replace("assert 3 == 4", "assert 3 == 5")
    second, decision = session_dedup.apply(changed, "s1", cfg, None, command="pytest -q")
    assert second == changed, "changed content was replaced by a reference"
    assert decision.reason


def test_another_session_gets_no_reference(tmp_path):
    cfg = _cfg(tmp_path, **SAFE)
    session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
    other, _ = session_dedup.apply(TEXT, "s2", cfg, None, command="pytest -q")
    assert other == TEXT, "a reference crossed a session boundary"


def test_no_session_identity_means_no_reference(tmp_path):
    cfg = _cfg(tmp_path, **SAFE)
    session_dedup.apply(TEXT, "", cfg, None, command="pytest -q")
    second, decision = session_dedup.apply(TEXT, "", cfg, None, command="pytest -q")
    assert second == TEXT
    assert "session" in decision.reason.lower()


def test_a_dedup_failure_returns_the_payload_unchanged(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, **SAFE)

    def _boom(*a, **k):
        raise RuntimeError("store exploded")

    monkeypatch.setattr(session_dedup, "decide", _boom)
    out, decision = session_dedup.apply(TEXT, "s1", cfg, None, command="pytest -q")
    assert out == TEXT
    assert decision.action == session_dedup.EMIT_ORIGINAL
