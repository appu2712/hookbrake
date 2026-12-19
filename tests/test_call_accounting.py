"""Call accounting: each quantity counted separately, and an unknown request count left unknown.

The supervisor's correction: "one initial request plus one per completed tool call" is a serial-loop derivation. When a
host returns several tool calls from one turn, or runs them in parallel, the loop collapses and that formula overstates.
The tests below pin the separated fields and the batch behaviour that made the old figure wrong.
"""
from __future__ import annotations

from hookbrake import canary_guards as cg


def _tool(command: str = "bash task.sh", kind: str = "item.completed", call_id: str = "c1") -> dict:
    return {"type": kind, "item": {"type": "command_execution", "id": call_id, "command": command}}


def _msg(text: str = "ok") -> dict:
    return {"type": "item.completed", "item": {"type": "agent_message", "text": text}}


def test_provider_requests_is_unknown_rather_than_derived():
    got = cg.call_accounting([_tool(), _msg()])
    assert got["provider_requests"] is None
    assert "unknown" in got["basis"]


def test_a_single_call_sequence_counts_turns_calls_and_one_batch():
    got = cg.call_accounting([_tool(), _msg()])
    assert got["model_turns"] == 1
    assert got["tool_calls"] == 1
    assert got["tool_batches"] == 1
    assert got["inferred_round_trips_lower_bound"] == 2


def test_two_calls_returned_in_one_batch_are_one_batch_not_two_round_trips():
    """The correction in one test: two calls from one turn need one result-carrying request, not two."""
    events = [_tool(call_id="a", kind="item.started"), _tool("cat b", kind="item.started", call_id="b"),
              _tool(call_id="a"), _tool("cat b", call_id="b"), _msg()]
    got = cg.call_accounting(events)
    assert got["tool_calls"] == 2
    assert got["tool_batches"] == 1
    assert got["inferred_round_trips_lower_bound"] == 2, "turns + batches"
    assert got["inferred_round_trips_upper_bound"] == 3, "turns + calls, the serial formula, now labelled an upper bound"


def test_sequential_calls_are_separate_batches():
    events = [_tool(call_id="a"), _msg("first"), _tool("cat b", call_id="b"), _msg("second")]
    got = cg.call_accounting(events)
    assert got["model_turns"] == 2
    assert got["tool_batches"] == 2
    assert got["inferred_round_trips_lower_bound"] == 4


def test_a_call_emitted_as_both_started_and_completed_is_counted_once():
    got = cg.call_accounting([_tool(kind="item.started", call_id="a"), _tool(call_id="a"), _msg()])
    assert got["tool_calls"] == 1


def test_polling_operations_are_counted_separately_from_work():
    events = [_tool("sleep 30"), _tool("cat build.log", call_id="b"), _msg()]
    got = cg.call_accounting(events)
    assert got["tool_calls"] == 2
    assert got["polling_operations"] == 1


def test_a_stream_with_no_tool_calls_reports_no_round_trip_estimate():
    got = cg.call_accounting([_msg()])
    assert got["model_turns"] == 1
    assert got["tool_calls"] == 0
    assert got["inferred_round_trips_lower_bound"] == 1


def test_the_gate_blocks_an_arm_whose_negative_canary_moved():
    gate = cg.canary_gate(cg.Guard(True), cg.Guard(False, "control output changed"), arm="A")
    assert not gate.ok and gate.reason.startswith("BLOCKED") and "negative" in gate.reason


def test_the_gate_blocks_an_arm_whose_positive_canary_failed():
    gate = cg.canary_gate(cg.Guard(False, "mechanism absent"), cg.Guard(True), arm="B")
    assert not gate.ok and "positive" in gate.reason


def test_the_gate_passes_only_with_both():
    assert cg.canary_gate(cg.Guard(True), cg.Guard(True), arm="A").ok
