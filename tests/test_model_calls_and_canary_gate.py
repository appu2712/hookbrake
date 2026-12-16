"""Model calls per task, and the canary gate that must pass before an arm spends anything.

The supervisor's first metric is model calls per correctly completed task. The hosts do not report a request count, so
the instrument derives round trips from the event stream: one initial request plus one per completed tool call. It is a
lower bound on requests and an exact count of the model's turns through the tool loop. Every figure it produces is
labelled as derived, never as host-reported.
"""
from __future__ import annotations

from hookbrake import canary_guards as cg


def _cmd(command: str = "bash task.sh", kind: str = "item.completed") -> dict:
    return {"type": kind, "item": {"type": "command_execution", "command": command}}


def test_one_command_and_one_answer_is_two_model_calls():
    events = [_cmd(), {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}]
    got = cg.model_calls(events)
    assert got["calls"] == 2
    assert got["tool_calls"] == 1
    assert "derived" in got["basis"]


def test_each_extra_tool_call_adds_a_round_trip():
    events = [_cmd(), _cmd("cat out.txt"), _cmd("grep -n x out.txt"),
              {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}]
    assert cg.model_calls(events)["calls"] == 4


def test_completed_items_are_counted_once_even_when_started_is_also_emitted():
    events = [_cmd(kind="item.started"), _cmd(kind="item.completed"),
              _cmd("cat f", kind="item.started"), _cmd("cat f", kind="item.completed")]
    assert cg.model_calls(events)["tool_calls"] == 2


def test_started_only_streams_still_count():
    assert cg.model_calls([_cmd(kind="item.started")])["tool_calls"] == 1


def test_a_stream_with_no_tool_calls_is_one_call():
    assert cg.model_calls([{"type": "item.completed", "item": {"type": "agent_message", "text": "hi"}}])["calls"] == 1


def test_the_gate_blocks_an_arm_whose_negative_canary_moved():
    gate = cg.canary_gate(cg.Guard(True), cg.Guard(False, "control output changed"), arm="A")
    assert not gate.ok
    assert gate.reason.startswith("BLOCKED")
    assert "negative" in gate.reason


def test_the_gate_blocks_an_arm_whose_positive_canary_failed():
    gate = cg.canary_gate(cg.Guard(False, "mechanism absent"), cg.Guard(True), arm="B")
    assert not gate.ok
    assert "positive" in gate.reason


def test_the_gate_passes_only_with_both():
    assert cg.canary_gate(cg.Guard(True), cg.Guard(True), arm="A").ok
