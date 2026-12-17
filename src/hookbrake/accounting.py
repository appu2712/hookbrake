"""What a session actually cost, separated into the things the directive says must not be mixed.

Correction 8 of the preconditions: token consumption, estimated list-price cost, actual billing, tool calls, model
requests and subscription quota are six different quantities. Mixing them is how a saving becomes a story, so this module
keeps them apart and refuses to fill a quantity the host did not report.

What this host reports, read from the archived streams rather than assumed:

  * a usage block on every agent_response step, so per-turn token counts exist;
  * a usage block on the terminal result event, which equals the sum of the per-turn blocks (checked on three sessions);
  * for every tool step: the tool name, its parameters and its full output, so tool calls and their sizes are countable;
  * and nothing at all about provider requests, billing, or how many model requests produced a turn.

So `model_requests`, `provider_requests` and `actual_billing` stay None. They are unknown, not zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

TOKEN_FIELDS = ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens", "total_tokens")


@dataclass(frozen=True)
class SessionAccounting:
    tokens: Mapping[str, int] | None          # the host's own session total
    per_turn: tuple[Mapping[str, int], ...]   # one per agent_response step
    model_turns: int                          # response steps; a count of turns, not of provider requests
    tool_calls: tuple[Mapping[str, object], ...]
    tool_output_chars: int
    tokens_sum_matches: bool
    model_requests: None = None               # unknown: the host does not report them
    provider_requests: None = None            # unknown
    actual_billing: None = None               # unknown: subscription, not metered billing
    list_price_estimate: float | None = None  # only when a price is supplied, and labelled an estimate
    quota: Mapping[str, object] | None = None # read separately from the subscription, never derived from tokens

    def as_dict(self) -> dict:
        return {
            "tokens": dict(self.tokens) if self.tokens else None,
            "model_turns": self.model_turns,
            "tool_calls": [dict(call) for call in self.tool_calls],
            "tool_output_chars": self.tool_output_chars,
            "tokens_sum_matches": self.tokens_sum_matches,
            "model_requests": self.model_requests,
            "provider_requests": self.provider_requests,
            "actual_billing": self.actual_billing,
            "list_price_estimate": self.list_price_estimate,
            "quota": dict(self.quota) if self.quota else None,
            "unknown": [name for name in ("model_requests", "provider_requests", "actual_billing")
                        if getattr(self, name) is None],
        }


def _usage(node) -> Mapping[str, int] | None:
    if not isinstance(node, dict):
        return None
    if any(type(node.get(field)) is not int for field in TOKEN_FIELDS):
        return None
    return {field: node[field] for field in TOKEN_FIELDS}


def from_stream(events: Sequence[dict], *, price_per_million: float | None = None,
                quota: Mapping[str, object] | None = None) -> SessionAccounting:
    """One session's separated account. `events` are the parsed stream lines, in order."""
    results = [event.get("result") for event in events if isinstance(event, dict) and event.get("event") == "result"]
    if len(results) != 1:
        # No terminal event, or several: the session's own total is unknown and nothing here can invent one.
        tokens = None
    else:
        tokens = _usage((results[0] or {}).get("usage"))

    per_turn = []
    tools = []
    for event in events:
        step = (event or {}).get("step_update") if isinstance(event, dict) else None
        if not isinstance(step, dict) or step.get("state") != "DONE":
            continue
        if step.get("step_type") == "agent_response":
            usage = _usage(step.get("usage"))
            if usage:
                per_turn.append(usage)
        elif step.get("step_type") == "tool":
            info = step.get("tool_info") or {}
            tools.append({"name": step.get("tool_name"), "output_chars": len(str(info.get("output", "")))})

    summed = sum(turn["total_tokens"] for turn in per_turn)
    matches = bool(tokens) and tokens["total_tokens"] == summed
    estimate = None
    if price_per_million is not None and tokens:
        estimate = round(tokens["total_tokens"] / 1_000_000 * price_per_million, 6)
    return SessionAccounting(tokens=tokens, per_turn=tuple(per_turn), model_turns=len(per_turn),
                             tool_calls=tuple(tools), tool_output_chars=sum(t["output_chars"] for t in tools),
                             tokens_sum_matches=matches, list_price_estimate=estimate, quota=quota)
