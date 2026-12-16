"""Fifth directive, section 10: session deduplication, tested for the cases it must refuse as well as the ones it serves."""

from __future__ import annotations

import json

import pytest

from hookbrake import session_dedup as sd

SAFE = sd.HostContract(supports_references=True, recovery_verified=True, tolerates_truncation=True,
                       retains_delivered_content=True)
UNSAFE = sd.HostContract()

def _exposed(store, session_id, text, **kw):
    """Record a delivery as a host-reported exposure, which is what a safe contract means (06.2).

    A delivery recorded with no availability evidence is `unknown`, and `unknown` is not a yes, so a row that wants to
    test the reference path has to record the availability the host contract asserts.
    """
    kw.setdefault("availability", sd.AVAILABLE)
    kw.setdefault("availability_basis", sd.BASIS_HOST)
    return store.record(session_id, text, **kw)


def _store(tmp_path):
    return sd.SessionStore(tmp_path / "deliveries.json")


def test_identical_output_becomes_a_reference_only_under_a_safe_contract(tmp_path):
    store = _store(tmp_path)
    text = "=== 2 failed, 398 passed ===\n" * 20
    _exposed(store, "s1", text)
    safe = sd.decide(text, "s1", store, SAFE)
    assert safe.kind == sd.IDENTICAL and safe.action == sd.REFERENCE
    assert "delivery 1" in safe.payload

    unsafe = sd.decide(text, "s1", store, UNSAFE)
    assert unsafe.action == sd.EMIT_ORIGINAL
    assert unsafe.payload == text, "without a safe contract the original is retained"


def test_changed_output_is_never_replaced_by_a_reference(tmp_path):
    store = _store(tmp_path)
    _exposed(store, "s1", "line one\nline two\nline three\n")
    decision = sd.decide("completely different content here\n", "s1", store, SAFE)
    assert decision.kind == sd.CHANGED
    assert decision.action == sd.EMIT_ORIGINAL
    assert decision.payload == "completely different content here\n"


def test_similar_but_distinct_output_is_reported_and_emitted(tmp_path):
    store = _store(tmp_path)
    base = " ".join(f"assert value_{i} == expected_{i}" for i in range(40))
    changed = base.replace("value_7", "value_77")
    _exposed(store, "s1", base)
    decision = sd.decide(changed, "s1", store, SAFE)
    assert decision.kind == sd.SIMILAR
    assert decision.action == sd.EMIT_ORIGINAL
    assert decision.payload == changed, "the difference is the part the agent needs"


def test_a_repeated_source_read_is_named_as_one(tmp_path):
    store = _store(tmp_path)
    body = "def handler():\n    return 1\n" * 30
    _exposed(store, "s1", body, command="cat src/mod.py")
    decision = sd.decide(body, "s1", store, SAFE, command="cat src/mod.py")
    assert decision.kind == sd.SOURCE_READ
    assert "source read" in decision.payload


def test_a_repeated_diagnostic_run_says_the_rerun_was_not_suppressed(tmp_path):
    store = _store(tmp_path)
    body = "\n".join(f"tests/t.py::test_{i} FAILED" for i in range(30))
    _exposed(store, "s1", body)
    decision = sd.decide(body, "s1", store, SAFE)
    assert decision.kind == sd.DIAGNOSTIC
    assert "not suppressed" in decision.payload


def test_small_previously_delivered_metadata_is_classified_as_metadata(tmp_path):
    store = _store(tmp_path)
    _exposed(store, "s1", "On branch main\nnothing to commit\n")
    decision = sd.decide("On branch main\nnothing to commit\n", "s1", store, SAFE)
    assert decision.kind == sd.METADATA


def test_an_unknown_session_identity_disables_deduplication(tmp_path):
    store = _store(tmp_path)
    text = "payload\n" * 100
    _exposed(store, "s1", text)
    for missing in (None, ""):
        decision = sd.decide(text, missing, store, SAFE)
        assert decision.action == sd.EMIT_ORIGINAL
        assert "session identity" in decision.reason


def test_another_sessions_delivery_is_not_a_repeat(tmp_path):
    store = _store(tmp_path)
    text = "payload\n" * 100
    _exposed(store, "s1", text)
    decision = sd.decide(text, "s2", store, SAFE)
    assert decision.action == sd.EMIT_ORIGINAL


def test_the_store_persists_and_reloads_without_becoming_a_result_cache(tmp_path):
    store = _store(tmp_path)
    text = "output\n" * 50
    _exposed(store, "s1", text)
    store.save()
    reloaded = sd.SessionStore(tmp_path / "deliveries.json")
    decision = sd.decide(text, "s1", reloaded, SAFE)
    assert decision.action == sd.REFERENCE
    # A cache would answer a question. This store only remembers what was delivered, so different content is different.
    other = sd.decide("output\n" * 50 + "extra\n", "s1", reloaded, SAFE)
    assert other.kind in (sd.SIMILAR, sd.CHANGED)
    assert other.action == sd.EMIT_ORIGINAL


def test_a_corrupt_store_degrades_to_no_history_rather_than_raising(tmp_path):
    path = tmp_path / "deliveries.json"
    path.write_text("{not json", encoding="utf-8")
    store = sd.SessionStore(path)
    decision = sd.decide("anything\n", "s1", store, SAFE)
    assert decision.action == sd.EMIT_ORIGINAL


@pytest.mark.parametrize("contract", [
    sd.HostContract(supports_references=True),
    sd.HostContract(supports_references=True, recovery_verified=True),
    sd.HostContract(supports_references=True, recovery_verified=True, tolerates_truncation=True),
    sd.HostContract(retains_delivered_content=True, tolerates_truncation=True, recovery_verified=True),
])
def test_a_partial_contract_is_not_enough(tmp_path, contract):
    store = _store(tmp_path)
    text = "payload\n" * 100
    _exposed(store, "s1", text)
    assert not contract.references_are_safe
    assert sd.decide(text, "s1", store, contract).action == sd.EMIT_ORIGINAL


def test_compaction_and_truncation_are_the_reason_for_the_retention_requirement():
    """The contract's own wording: a host that may drop delivered content cannot be referenced."""
    doc = (sd.HostContract.__doc__ or "").lower()
    assert "truncation" in doc
    assert "recovering a reference" in doc, doc


# ------------------------------------------------------------------ wired into the wrapper and the hook path

def _safe_cfg(tmp_path, **overrides):
    from hookbrake.config import HookBrakeConfig

    cfg = HookBrakeConfig(home_dir=tmp_path)
    cfg.session_dedup = True
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


SAFE_FLAGS = dict(host_reference_support=True, host_recovery_verified=True, host_truncation_tolerant=True,
                  host_retains_delivered=True)


def test_the_wrapper_emits_the_original_twice_when_the_host_contract_is_unsafe(tmp_path):
    """The default host contract refuses references, so an identical second run still delivers its output."""
    import io
    import sys
    from contextlib import redirect_stdout
    from unittest import mock

    from hookbrake import wrapper

    cfg = _safe_cfg(tmp_path)
    body = "".join(f"tests/t.py::test_{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(200))
    cmd = [sys.executable, "-c", f"import sys; sys.stdout.write({body!r})"]
    outputs = []
    for _ in range(2):
        buf = io.StringIO()
        with mock.patch.object(wrapper, "load_config", lambda *a, **k: cfg), redirect_stdout(buf):
            wrapper.run_wrapped_command(cmd, session_id="dedup-sess", cwd=str(tmp_path), compact=True, config=cfg)
        outputs.append(buf.getvalue())
    assert "FAILED" in outputs[0]
    assert "FAILED" in outputs[1], "an unsafe host contract must not turn the second delivery into a reference"


def test_the_wrapper_emits_a_reference_when_all_four_conditions_hold(tmp_path):
    import io
    import sys
    from contextlib import redirect_stdout
    from unittest import mock

    from hookbrake import wrapper

    cfg = _safe_cfg(tmp_path, **SAFE_FLAGS)
    body = "".join(f"tests/t.py::test_{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(200))
    cmd = [sys.executable, "-c", f"import sys; sys.stdout.write({body!r})"]
    outputs = []
    for _ in range(2):
        buf = io.StringIO()
        with mock.patch.object(wrapper, "load_config", lambda *a, **k: cfg), redirect_stdout(buf):
            wrapper.run_wrapped_command(cmd, session_id="dedup-sess", cwd=str(tmp_path), compact=True, config=cfg)
        outputs.append(buf.getvalue())
    assert "FAILED" in outputs[0]
    assert "delivered earlier in this session" in outputs[1], outputs[1][:200]
    assert len(outputs[1]) < len(outputs[0])


def test_the_hook_path_uses_the_same_gate(tmp_path):
    import io
    import json
    import os
    import sys
    from contextlib import redirect_stdout
    from unittest import mock

    from hookbrake import cli

    body = "".join(f"tests/t.py::test_{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(2000))
    event = {"hook_event_name": "PostToolUse", "session_id": "hook-dedup", "tool_name": "Bash",
             "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": body, "exitCode": 1}, "cwd": "."}
    outs = []
    for _ in range(2):
        out = io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(tmp_path),
                                          "HOOKBRAKE_COMPACT_THRESHOLD_CHARS": "1500"}), \
                mock.patch.object(sys, "stdin", stdin), redirect_stdout(out):
            cli.main(["hook"])
        outs.append(out.getvalue())
    assert "FAILED" in outs[0]
    assert "FAILED" in outs[1], "the default host contract refuses references on the hook path too"


def test_a_dedup_failure_never_loses_the_payload(tmp_path, monkeypatch):
    from hookbrake import session_dedup as _sd

    def _boom(*a, **k):
        raise RuntimeError("store unavailable")

    monkeypatch.setattr(_sd, "SessionStore", _boom)
    cfg = _safe_cfg(tmp_path, **SAFE_FLAGS)
    payload, decision = _sd.apply("some output\n", "s1", cfg, None, command="cat x")
    assert payload == "some output\n"
    assert decision.action == _sd.EMIT_ORIGINAL
