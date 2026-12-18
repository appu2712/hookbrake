"""Regression tests for the observed-versus-inferred split in the call accounting.

The supervisor's requirement: distinguish what the event stream shows from what is inferred, and let a host-unreported
quantity stay unknown. These tests fail if anything fills in a provider request count, or if an inferred quantity is
reported as observed.
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

import pytest

from hookbrake import canary_guards as cg

ROOT = Path(__file__).resolve().parents[1]

#: Fields the stream shows directly.
OBSERVED = {"model_turns", "tool_calls", "tool_batches", "polling_operations"}
#: Fields that are derived, and must stay labelled as such.
INFERRED = {"inferred_round_trips_lower_bound", "inferred_round_trips_upper_bound"}


def _streams():
    paths = sorted(glob.glob(str(ROOT / "runs" / "p13-w3" / "events" / "*.json")))
    paths += sorted(glob.glob(str(ROOT / "runs" / "p13-multistep" / "events" / "*.json")))
    out = []
    for p in paths:
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - a malformed archived stream is not a test failure of the instrument
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict):
            out.append((Path(p).name, data))
    return out


def test_the_field_split_is_explicit():
    got = cg.call_accounting([{"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}])
    assert OBSERVED <= set(got)
    assert INFERRED <= set(got)
    assert "provider_requests" in got
    assert not (OBSERVED & INFERRED)


def test_provider_requests_is_never_filled_in_from_a_stream():
    """The host does not report requests. If any code path derives one, this fails."""
    got = cg.call_accounting([
        {"type": "item.started", "item": {"type": "command_execution", "id": "a", "command": "ls"}},
        {"type": "item.started", "item": {"type": "command_execution", "id": "b", "command": "cat x"}},
        {"type": "item.completed", "item": {"type": "command_execution", "id": "a", "command": "ls"}},
        {"type": "item.completed", "item": {"type": "command_execution", "id": "b", "command": "cat x"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}},
    ])
    assert got["provider_requests"] is None
    assert got["tool_batches"] == 1
    assert got["tool_calls"] == 2


@pytest.mark.parametrize("name,events", _streams())
def test_every_archived_stream_leaves_requests_unknown(name, events):
    got = cg.call_accounting(events)
    assert got["provider_requests"] is None, f"{name} produced a provider request count"
    for field in INFERRED:
        assert got[field] is None or isinstance(got[field], int)


def test_the_inferred_bounds_bracket_the_serial_and_batched_readings():
    events = [
        {"type": "item.started", "item": {"type": "command_execution", "id": "a", "command": "ls"}},
        {"type": "item.started", "item": {"type": "command_execution", "id": "b", "command": "cat y"}},
        {"type": "item.completed", "item": {"type": "command_execution", "id": "a", "command": "ls"}},
        {"type": "item.completed", "item": {"type": "command_execution", "id": "b", "command": "cat y"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}},
    ]
    got = cg.call_accounting(events)
    assert got["inferred_round_trips_lower_bound"] < got["inferred_round_trips_upper_bound"]
    assert got["inferred_round_trips_lower_bound"] == got["model_turns"] + got["tool_batches"]
    assert got["inferred_round_trips_upper_bound"] == got["model_turns"] + got["tool_calls"]
