"""What an agent actually did, interaction by interaction.

Precondition 3 asks for invocation, adoption, rejection, fallback, repeated retrieval and tool execution to be
instrumented. The host reports every tool step with its name, parameters and output, so all of that can be read from a
stream already on disk - no live call, no new provider request.

The distinction that matters for our own question: an interaction is a turn the model took. Repeats, retries after a
failure and re-reads of something already seen are interactions that produced no new information, and they are what the
Rust wait-hint result was really removing.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Sequence

FAILURE_MARKERS = ("Command exited with code", "error", "Error", "FAILED", "Traceback")


@dataclass(frozen=True)
class Interactions:
    tool_calls: tuple
    by_name: dict
    repeated: tuple
    failures: tuple
    fallbacks: tuple
    distinct_targets: int
    total: int

    def as_dict(self) -> dict:
        return {"total": self.total, "by_name": dict(self.by_name), "distinct_targets": self.distinct_targets,
                "repeated": list(self.repeated), "failures": list(self.failures), "fallbacks": list(self.fallbacks)}


def _args_key(params) -> str:
    """A stable identity for a call, so 'the same call twice' is comparable across turns."""
    try:
        return json.dumps(params, sort_keys=True)
    except (TypeError, ValueError):
        return str(params)


def _looks_like_failure(output: str) -> bool:
    head = output[:200]
    if "Command exited with code 0" in head:
        return False
    return any(marker in head for marker in FAILURE_MARKERS)


def summarise(events: Sequence[dict]) -> Interactions:
    calls = []
    for event in events:
        step = (event or {}).get("step_update") if isinstance(event, dict) else None
        if not isinstance(step, dict) or step.get("state") != "DONE" or step.get("step_type") != "tool":
            continue
        info = step.get("tool_info") or {}
        output = str(info.get("output", ""))
        calls.append({"name": step.get("tool_name"), "args": _args_key(info.get("parameters")),
                      "output_chars": len(output), "failed": _looks_like_failure(output)})

    by_name = {}
    for call in calls:
        by_name[call["name"]] = by_name.get(call["name"], 0) + 1

    seen = {}
    repeated = []
    for index, call in enumerate(calls):
        key = (call["name"], call["args"])
        if key in seen:
            repeated.append({"name": call["name"], "first": seen[key], "again": index})
        else:
            seen[key] = index

    failures = [{"index": i, "name": call["name"]} for i, call in enumerate(calls) if call["failed"]]

    fallbacks = []
    for i, call in enumerate(calls[:-1]):
        nxt = calls[i + 1]
        if call["failed"] and nxt["name"] != call["name"] and nxt["args"] == call["args"]:
            fallbacks.append({"after": call["name"], "used": nxt["name"]})

    return Interactions(tool_calls=tuple(calls), by_name=by_name, repeated=tuple(repeated),
                        failures=tuple(failures), fallbacks=tuple(fallbacks),
                        distinct_targets=len({call["args"] for call in calls}), total=len(calls))
