"""P09 gate, exercised against mock fixtures only.

The gate sentence this file is written against: "supported path truly alters model-visible result where claimed, native
unsupported paths no-op, all policy enforced, no duplicate exposure unmeasured by default, no error/status change,
schema/tool overhead accounted. Unverified adapters remain disabled/experimental."

Each test names the clause it holds. No test here contacts a host or a provider: every number is local characters.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from hookbrake import mcp_mediation as mm  # noqa: E402
from hookbrake.retrieval import search_dirs  # noqa: E402
from hookbrake.retrieval import read as read_handle  # noqa: E402
import mcp_mock as fx  # noqa: E402

POLICY = mm.UpstreamPolicy(allowed_tools=frozenset({"logs__pytest", "docs__read"}))
VERIFIED = mm.HostContract(name="fixture-host", replacement_verified=True)
UNVERIFIED = mm.HostContract(name="fixture-host-unverified", replacement_verified=False)


def _mediator(results, tmp_path, *, mode="explicit", host=VERIFIED, **kw):
    up = fx.MockUpstream(results)
    med = mm.Mediator(up, POLICY, mode=mode, artifacts_dir=tmp_path, **kw)
    return up, med


# -- 1. the supported path truly alters the model-visible result where claimed --------------------------------------
def test_gate_supported_path_alters_the_model_visible_text(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.text_result(log)}, tmp_path)
    out = med.mediate("logs__pytest", {"path": "logs/pytest.txt"}, VERIFIED)
    assert out.action == "replaced", out.reason
    shown = out.result["content"][0]["text"]
    assert len(shown) < len(log) / 10, "the model-visible text was not actually shortened"
    assert shown != log, "identical text is not a replacement"
    assert fx.MARKER in shown, "the decisive failure line must survive the replacement"
    assert out.model_visible_chars_before == len(log)
    assert out.model_visible_chars_after == len(shown)


def test_gate_the_replaced_text_keeps_the_original_reachable_by_handle(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.text_result(log)}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.handle, "a replacement without a handle loses the original"
    assert read_handle(out.handle, search_dirs(tmp_path)) == log


def test_gate_a_replacement_preserves_typed_parts_and_structured_content(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.mixed_result(log)}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.action == "replaced"
    parts = out.result["content"]
    assert [p["type"] for p in parts] == ["text", "image", "audio", "resource_link", "resource"]
    assert parts[1]["data"] == "iVBORw0KGgo=" and parts[2]["mimeType"] == "audio/wav"
    assert parts[3]["uri"] == "file:///tmp/fixture.txt"
    assert parts[4]["resource"] == {"uri": "file:///tmp/fixture.txt", "text": "hello"}
    assert out.result["structuredContent"] == {"total": 6, "expected": 7, "items": [1, 2, 3]}, \
        "structured content must be passed as an object, never stringified"


# -- 2. native unsupported paths no-op -----------------------------------------------------------------------------
def test_gate_unverified_host_gets_the_envelope_byte_for_byte(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.text_result(log)}, tmp_path)
    out = med.mediate("logs__pytest", {}, UNVERIFIED)
    assert out.action == "no-op" and out.reason == "replacement_unverified"
    assert out.result["content"][0]["text"] == log
    assert out.model_visible_chars_before == out.model_visible_chars_after


def test_gate_mediation_off_is_a_pure_passthrough(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.text_result(log)}, tmp_path, mode="off")
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.action == "no-op" and out.reason == "mediation_off"
    assert out.result["content"][0]["text"] == log
    assert "_meta" not in out.result, "a passthrough must not add fields the upstream never sent"
    assert up.call_count == 1


def test_gate_an_unknown_content_type_is_preserved_not_rewritten(tmp_path):
    up, med = _mediator({"logs__pytest": fx.unknown_part_result()}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.action == "no-op" and out.reason == "envelope_not_mediated:unknown_part_type:hologram"
    assert out.result["content"] == [{"type": "hologram", "payload": "???"}]


def test_gate_an_oversized_response_is_preserved_not_truncated(tmp_path):
    log = fx.pytest_log(chars=30_000)
    up = fx.MockUpstream({"logs__pytest": fx.text_result(log)})
    med = mm.Mediator(up, mm.UpstreamPolicy(allowed_tools=frozenset({"logs__pytest"}), max_response_chars=1000),
                      mode="explicit", artifacts_dir=tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.action == "no-op" and out.reason == "response_over_limit_preserved"
    assert out.result["content"][0]["text"] == log


# -- 3. policy enforced ---------------------------------------------------------------------------------------------
def test_gate_an_unauthorized_upstream_tool_is_refused_before_any_call(tmp_path):
    up, med = _mediator({"logs__pytest": fx.text_result("ok")}, tmp_path)
    out = med.mediate("shell__exec", {"cmd": "rm -rf /"}, VERIFIED)
    assert out.action == "refused" and out.upstream_calls == 0
    assert up.call_count == 0, "a refused tool must never reach the upstream"
    assert out.result["isError"] is True
    assert "not authorized" in out.result["content"][0]["text"]
    assert "_meta" not in out.result, "a refusal must not be dressed as an upstream answer"


def test_gate_oversized_arguments_are_refused_before_any_call(tmp_path):
    up = fx.MockUpstream({"logs__pytest": fx.text_result("ok")})
    med = mm.Mediator(up, mm.UpstreamPolicy(allowed_tools=frozenset({"logs__pytest"}), max_arguments_chars=50),
                      mode="explicit", artifacts_dir=tmp_path)
    out = med.mediate("logs__pytest", {"q": "x" * 200}, VERIFIED)
    assert out.action == "refused" and up.call_count == 0


def test_gate_each_call_in_a_batch_passes_policy_independently(tmp_path):
    up, med = _mediator({"logs__pytest": fx.text_result("small output"), "docs__read": fx.text_result("doc")},
                        tmp_path)
    outcomes = med.mediate_batch([("logs__pytest", {}), ("shell__exec", {}), ("docs__read", {})], VERIFIED)
    assert [o.action for o in outcomes] == ["no-op", "refused", "no-op"]
    assert [c[0] for c in up.calls] == ["logs__pytest", "docs__read"], "only authorized tools reached upstream"


def test_gate_an_invalid_mode_is_a_caller_error(tmp_path):
    with pytest.raises(mm.MediationError):
        mm.Mediator(fx.MockUpstream({}), POLICY, mode="automatic")


# -- 4. no duplicate exposure unmeasured by default -----------------------------------------------------------------
def test_gate_default_mediation_adds_no_second_representation(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.text_result(log)}, tmp_path, mode="off")
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert len(out.result["content"]) == 1
    assert json.dumps(out.result["content"]).count("test session starts") == 1


def test_gate_a_replacement_does_not_duplicate_the_payload_in_meta(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.text_result(log)}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    wire = json.dumps(out.result)
    assert wire.count(fx.MARKER) <= 2, "the failure line should appear once in the text, not once per field"
    assert len(wire) < len(log), "the whole mediated result must be smaller than the upstream text"


def test_gate_duplicate_payload_switch_default_is_unchanged(tmp_path):
    """P09 09.4: the C19 duplicate stays as it is until a live host proves which field it reads."""
    from hookbrake.config import HookBrakeConfig

    assert HookBrakeConfig().mcp_duplicate_payload is True


# -- 5. no error/status change -------------------------------------------------------------------------------------
def test_gate_an_upstream_error_stays_an_error(tmp_path):
    log = fx.pytest_log()
    up, med = _mediator({"logs__pytest": fx.text_result(log, is_error=True, error_code="E_UPSTREAM")}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.action == "no-op" and out.reason == "upstream_error"
    assert out.result["isError"] is True
    assert out.result["content"][0]["text"] == log, "an error result must not be compacted into a summary"
    assert "_meta" in out.result and out.result["_meta"][mm.META_KEY]["reason"] == "upstream_error"


def test_gate_a_success_stays_a_success(tmp_path):
    up, med = _mediator({"logs__pytest": fx.text_result("short output")}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.result["isError"] is False


def test_gate_the_result_type_field_follows_the_protocol_revision(tmp_path):
    up, med = _mediator({"logs__pytest": fx.text_result("x")}, tmp_path)
    modern = med.mediate("logs__pytest", {}, VERIFIED)
    legacy = med.mediate("logs__pytest", {}, mm.HostContract(name="legacy", protocol="2025-11-25"))
    assert modern.result["resultType"] == "complete"
    assert "resultType" not in legacy.result, "a legacy revision must not receive a modern-only field"


def test_gate_a_secret_in_a_text_part_is_redacted_without_changing_status(tmp_path):
    up, med = _mediator({"logs__pytest": fx.text_result("key %s leaked" % fx.AWS_KEY)}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert fx.AWS_KEY not in json.dumps(out.result)
    assert out.redactions >= 1
    assert out.result["isError"] is False


# -- 6. exactly one upstream invocation ----------------------------------------------------------------------------
@pytest.mark.parametrize("host", [VERIFIED, UNVERIFIED])
@pytest.mark.parametrize("mode", ["off", "explicit"])
def test_gate_exactly_one_upstream_call_on_every_path(tmp_path, host, mode):
    up, med = _mediator({"logs__pytest": fx.text_result(fx.pytest_log())}, tmp_path, mode=mode)
    out = med.mediate("logs__pytest", {"a": 1}, host)
    assert up.call_count == 1 and out.upstream_calls == 1
    assert up.calls[0][2] == out.invocation_id, "the invocation id must be the one the upstream was given"


def test_gate_the_invocation_id_is_unique_per_call(tmp_path):
    up, med = _mediator({"logs__pytest": fx.text_result("x")}, tmp_path)
    a = med.mediate("logs__pytest", {}, VERIFIED)
    b = med.mediate("logs__pytest", {}, VERIFIED)
    assert a.invocation_id != b.invocation_id
    assert [c[2] for c in up.calls] == [a.invocation_id, b.invocation_id]


# -- 7. schema and tool overhead accounted -------------------------------------------------------------------------
def test_gate_schema_overhead_is_measured_per_tool_and_in_total():
    tools = [
        {"name": "logs__pytest", "description": "read a pytest log", "inputSchema": {"type": "object"}},
        {"name": "docs__read", "description": "read a doc", "inputSchema": {"type": "object"}},
    ]
    cost = mm.schema_overhead(tools)
    assert cost["tool_count"] == 2
    assert cost["est_tokens_total"] == sum(t["tokens"] for t in cost["per_tool"])
    assert cost["duplicate_names"] == []
    assert "not a provider token count" in cost["measure"]


def test_gate_a_duplicated_tool_name_is_reported_not_hidden():
    tools = [{"name": "logs__pytest", "description": "a"}, {"name": "logs__pytest", "description": "b"}]
    assert mm.schema_overhead(tools)["duplicate_names"] == ["logs__pytest"]


def test_gate_the_mediation_module_never_claims_a_provider_token_count(tmp_path):
    up, med = _mediator({"logs__pytest": fx.text_result(fx.pytest_log())}, tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    meta = out.result["_meta"][mm.META_KEY]
    assert "local characters" in meta["measure"]
    assert "tokens" not in meta["measure"].split("no provider")[0]


def test_gate_a_broken_upstream_is_reported_not_invented(tmp_path):
    """An upstream that returns something untyped: no result is invented, and no crash reaches the server."""
    up = fx.MockUpstream({"logs__pytest": "not an envelope"})
    med = mm.Mediator(up, POLICY, mode="explicit", artifacts_dir=tmp_path)
    out = med.mediate("logs__pytest", {}, VERIFIED)
    assert out.action == "refused" and out.reason == "upstream_contract_violation"
    assert out.result["isError"] is True
    assert up.call_count == 1
