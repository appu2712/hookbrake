"""The six quantities stay separate, and what the host does not report stays unknown."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import accounting  # noqa: E402


def event(kind, **kw):
    return {"event": kind, **kw}


def stream(total=30, turns=(20, 10), tools=("run_command", "read_file")):
    events = [event("init", init={"tools": ["run_command"]})]
    for i, t in enumerate(turns):
        events.append(event("step_update", step_update={
            "step_type": "agent_response", "state": "DONE",
            "usage": {"input_tokens": t - 2, "output_tokens": 2, "thinking_tokens": 0, "cache_read_tokens": 0,
                      "total_tokens": t}}))
        if i < len(tools):
            events.append(event("step_update", step_update={
                "step_type": "tool", "state": "DONE", "tool_name": tools[i],
                "tool_info": {"parameters": {}, "output": "x" * 40}}))
    events.append(event("result", result={"status": "SUCCESS", "num_turns": 1, "usage": {
        "input_tokens": total - 4, "output_tokens": 4, "thinking_tokens": 0, "cache_read_tokens": 0,
        "total_tokens": total}}))
    return events


def test_the_quantities_are_kept_apart():
    acc = accounting.from_stream(stream())
    assert acc.tokens["total_tokens"] == 30
    assert acc.model_turns == 2 and acc.tokens_sum_matches is True
    assert [c["name"] for c in acc.tool_calls] == ["run_command", "read_file"]
    assert acc.tool_output_chars == 80
    # The host does not report these, so they are unknown rather than zero.
    assert acc.model_requests is None and acc.provider_requests is None and acc.actual_billing is None
    assert set(acc.as_dict()["unknown"]) == {"model_requests", "provider_requests", "actual_billing"}


def test_a_session_total_that_does_not_match_its_turns_is_flagged_not_averaged():
    events = stream(total=30, turns=(20, 5))
    acc = accounting.from_stream(events)
    assert acc.tokens_sum_matches is False


def test_no_terminal_event_means_no_total():
    events = [e for e in stream() if e["event"] != "result"]
    acc = accounting.from_stream(events)
    assert acc.tokens is None and acc.model_turns == 2
    assert acc.list_price_estimate is None


def test_a_list_price_estimate_is_only_produced_when_a_price_is_given_and_says_estimate():
    assert accounting.from_stream(stream()).list_price_estimate is None
    priced = accounting.from_stream(stream(), price_per_million=1.25)
    assert priced.list_price_estimate == round(30 / 1_000_000 * 1.25, 6)


def test_quota_is_carried_separately_and_never_derived_from_tokens():
    acc = accounting.from_stream(stream(), quota={"weekly_remaining_pct": 96})
    assert acc.quota == {"weekly_remaining_pct": 96}
    assert acc.tokens["total_tokens"] == 30
    assert acc.as_dict()["quota"]["weekly_remaining_pct"] == 96


def test_num_turns_is_not_used_as_a_model_request_count():
    # The host reports num_turns=1 for a session with two response steps; believing it would undercount by turns.
    acc = accounting.from_stream(stream())
    assert acc.model_turns == 2 and acc.model_requests is None
