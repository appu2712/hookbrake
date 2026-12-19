"""P10: the controlled request runtime, built against a mock provider and nothing else.

What this is. A minimal request owner that sits between a host and a provider-shaped request: it holds the authorised
original event log, classifies every message, builds a request plan, verifies that plan against invariants, and emits
exactly the plan it verified - or the exact native baseline if any invariant fails. It never rewrites a message it does
not understand, never promotes a tool result into an instruction, and never invents a cache hit.

What this is not. It is not wired to a live provider, and it cannot be: no supported request ownership is available in
this environment, so P10's live half is BLOCKED. Everything here is proven against a mock whose emit() returns the
request it was given, which is enough to prove the inert path is byte-identical and that the invariants hold. It is not
evidence of a provider saving, and the module says so rather than implying otherwise.

The posture is the same one the completeness gate took: when the runtime cannot establish that a plan preserves
everything it must, the answer is the native request, not a cleverer one.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Context classes, in the directive's own vocabulary.
PROTECTED = "protected"
WORKING = "working"
RECOVERABLE = "recoverable"
UNKNOWN = "unknown"

ROLES = ("system", "developer", "user", "assistant", "tool")

#: Content types this runtime understands. Anything else is UNKNOWN and stays, which is the whole point of the class.
KNOWN_CONTENT_TYPES = ("text", "tool_call", "tool_result", "reasoning", "attachment")

#: Markers that make a tool result mandatory evidence: a failure the task has not resolved.
UNRESOLVED_FAILURE_MARKERS = ("error", "failed", "FAIL", "Traceback", "panic:", "not found", "permission denied")


@dataclass(frozen=True)
class Message:
    id: str
    role: str
    content: str = ""
    content_type: str = "text"
    tool_call_id: Optional[str] = None          # on a tool result: the call it answers
    tool_name: Optional[str] = None
    tool_args: Optional[str] = None             # on an assistant tool call
    volatile: bool = False                      # carries a timestamp, counter or banner: never in a stable prefix
    snapshot: Optional[str] = None              # a proven retrieval route for a large result
    attachments: Tuple[str, ...] = ()

    @property
    def digest(self) -> str:
        body = json.dumps({"role": self.role, "content": self.content, "content_type": self.content_type},
                          sort_keys=True)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def to_wire(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_call_id:
            out["tool_call_id"] = self.tool_call_id
        if self.tool_name:
            out["name"] = self.tool_name
        if self.attachments:
            out["attachments"] = list(self.attachments)
        return out


@dataclass
class Request:
    """A provider-shaped request. The mock provider returns exactly this, so inert equality is checkable."""
    messages: List[Message] = field(default_factory=list)
    tools: List[Dict[str, Any]] = field(default_factory=list)
    model: str = "mock-1"
    settings: Dict[str, Any] = field(default_factory=dict)

    def wire(self) -> Dict[str, Any]:
        return {"model": self.model, "messages": [m.to_wire() for m in self.messages],
                "tools": list(self.tools), "settings": dict(self.settings)}

    def serialise(self) -> str:
        return json.dumps(self.wire(), sort_keys=True, ensure_ascii=False)


class MockProvider:
    """The only provider this runtime has ever talked to. It echoes, so equality is exact by construction."""

    name = "mock"

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.usage: Optional[Dict[str, Any]] = None

    def emit(self, request: Request) -> Dict[str, Any]:
        self.calls.append(request.wire())
        return {"request": request.wire(), "usage": self.usage, "stream": False}


def classify(message: Message) -> str:
    """Which of the four classes a message belongs to, decided by rules that never look at its age.

    Age is not a signal here on purpose: the directive says unknown content is not evicted by recency, and a large
    result is not recoverable just because it is old.
    """
    if message.content_type not in KNOWN_CONTENT_TYPES:
        return UNKNOWN
    if message.role in ("system", "developer", "user"):
        return PROTECTED
    if message.content_type == "tool_call":
        return PROTECTED          # a pending call is state needed for safe execution
    if message.content_type == "tool_result":
        if any(marker in message.content for marker in UNRESOLVED_FAILURE_MARKERS):
            return PROTECTED      # unresolved severe failure
        return RECOVERABLE if message.snapshot else WORKING
    if message.content_type == "reasoning":
        return WORKING
    if message.content_type == "attachment":
        return PROTECTED if message.attachments else UNKNOWN
    return WORKING


@dataclass
class Plan:
    messages: List[Message]
    reasons: List[str] = field(default_factory=list)
    fell_back: bool = False
    fallback_reason: str = ""

    def serialise(self) -> str:
        return Request(messages=self.messages).serialise()


@dataclass
class Invariant:
    ok: bool
    reason: str = ""


def check_invariants(baseline: Sequence[Message], plan: Sequence[Message]) -> Invariant:
    """Everything a plan must not break, checked before it is emitted.

    Protected coverage, tool pair integrity, order, role validity, and the absence of any message the plan invented.
    """
    by_id = {m.id: m for m in baseline}
    plan_ids = [m.id for m in plan]
    if len(set(plan_ids)) != len(plan_ids):
        return Invariant(False, "a message id appears twice")
    for mid in plan_ids:
        if mid not in by_id:
            return Invariant(False, f"the plan invented message {mid}")
    missing_protected = [m.id for m in baseline if classify(m) == PROTECTED and m.id not in plan_ids]
    if missing_protected:
        return Invariant(False, f"protected messages removed: {missing_protected}")
    # Tool calls and their results travel together: a call id present in the plan must have its call message, and a
    # call that has results in the plan must itself still be there.
    plan_call_ids = {m.tool_call_id for m in plan if m.content_type == "tool_call" and m.tool_call_id}
    for message in plan:
        if message.content_type == "tool_result" and message.tool_call_id:
            if message.tool_call_id not in plan_call_ids:
                return Invariant(False, f"tool result {message.id} kept without its call {message.tool_call_id}")
    for call in (m for m in baseline if m.content_type == "tool_call"):
        answered = any(m.content_type == "tool_result" and m.tool_call_id == call.tool_call_id for m in plan)
        if answered and call.id not in plan_ids:
            return Invariant(False, f"tool call {call.id} removed while its result is present")
    order = {mid: i for i, mid in enumerate(m.id for m in baseline)}
    positions = [order[mid] for mid in plan_ids]
    if positions != sorted(positions):
        return Invariant(False, "the plan reordered the conversation")
    for message in plan:
        if message.role not in ROLES:
            return Invariant(False, f"unknown role {message.role!r}")
    return Invariant(True)


def stable_prefix_length(messages: Sequence[Message]) -> int:
    """How many leading messages a cache would keep: the run before the first volatile one."""
    for index, message in enumerate(messages):
        if message.volatile:
            return index
    return len(messages)


def build_plan(baseline: Sequence[Message], *, limit_chars: Optional[int] = None) -> Plan:
    """The deterministic plan: keep everything except a recoverable duplicate that has a proven route back.

    No summarising, no rewriting, no reordering, no invented content. A recoverable message is replaced only when an
    identical earlier message is already in the plan and the later one carries a snapshot id, so the replacement is a
    reference to something that provably exists.
    """
    seen_digests: Dict[str, str] = {}
    kept: List[Message] = []
    reasons: List[str] = []
    for message in baseline:
        cls = classify(message)
        if cls == RECOVERABLE:
            earlier = seen_digests.get(message.digest)
            if earlier and message.snapshot:
                reasons.append(f"deduplicated {message.id} against {earlier}, route {message.snapshot}")
                continue
            seen_digests.setdefault(message.digest, message.id)
        elif cls == PROTECTED:
            seen_digests.setdefault(message.digest, message.id)
        kept.append(message)
    plan = Plan(messages=kept, reasons=reasons)
    invariant = check_invariants(baseline, kept)
    if not invariant.ok:
        return Plan(messages=list(baseline), reasons=[f"declined: {invariant.reason}"], fell_back=True,
                    fallback_reason=invariant.reason)
    if limit_chars is not None:
        size = len(plan.serialise())
        if size > limit_chars:
            return Plan(messages=list(baseline), reasons=[f"declined: plan {size} chars over limit {limit_chars}"],
                        fell_back=True, fallback_reason="context limit")
    return plan


class RequestOwner:
    """Owns the authorised original log, emits exactly one request, and records what it did and why."""

    def __init__(self, provider: MockProvider, *, mode: str = "inert") -> None:
        if mode not in ("inert", "plan"):
            raise ValueError(f"unknown mode {mode!r}")
        self.provider = provider
        self.mode = mode
        self.log: List[Message] = []

    def append(self, message: Message) -> None:
        self.log.append(message)

    def emit(self, request: Request, *, limit_chars: Optional[int] = None) -> Dict[str, Any]:
        if self.mode == "inert":
            plan = Plan(messages=list(request.messages), reasons=["inert: the documented request passes unchanged"])
        else:
            plan = build_plan(request.messages, limit_chars=limit_chars)
        emitted = Request(messages=plan.messages, tools=request.tools, model=request.model, settings=request.settings)
        response = self.provider.emit(emitted)
        response["plan"] = {"fell_back": plan.fell_back, "fallback_reason": plan.fallback_reason,
                            "reasons": plan.reasons, "messages": len(plan.messages)}
        return response
