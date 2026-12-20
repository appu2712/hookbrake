"""P09 explicit MCP mediation: HookBrake in front of an upstream MCP server it was deliberately configured to mediate.

Scope of this module, stated plainly because the directive's P09 gate is about honesty as much as behaviour:

* Mediation is **opt-in** (`mode="off"` by default -> the upstream envelope passes through untouched, one upstream
  call, no added representation). Nothing here connects to anything on its own: the caller supplies the upstream
  object and the policy. There is no discovery, no scanning of other tools and no proxy routing.
* A model-visible replacement happens **only** when the host contract is marked `replacement_verified`. That flag is
  False everywhere in this tree; a live host has never confirmed that it reads the replaced text. Until one does, the
  supported path is exercised against mock fixtures and the adapters that would use it stay disabled/experimental.
* The pipeline is the one P09 09.3 names: canonical tool call -> preflight (policy) -> upstream invocation exactly
  once -> capture typed result -> security -> verification -> eligible candidate -> protocol-correct result.
* Typed content is preserved, not collapsed: an image, audio, resource or resource_link part is passed through as the
  same object, `structuredContent` is never stringified, and `isError` is never flipped.
* What the numbers here are: characters, and mcpcost's characters/4 estimate. No provider token count exists without a
  live host and this module never claims one.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from .compactor import compact_output
from .mcpcost import measure_tool
from .redactor import redact_secrets

MODES = ("off", "explicit")
META_KEY = "hookbrake/mediation"

#: Content part types this module can carry through untouched.
PASSTHROUGH_TYPES = frozenset({"text", "image", "audio", "resource", "resource_link"})
#: Content part types it will not touch at all (unknown to it -> the envelope is preserved, never rewritten).
UNKNOWN_TYPE = "unknown"


class MediationError(ValueError):
    """A caller error (bad policy, bad upstream object), not a mediated result."""


@dataclass(frozen=True)
class HostContract:
    """What the host is known to do with a result. `replacement_verified` is the only thing that permits rewriting."""

    name: str
    protocol: str = "2026-07-28"
    replacement_verified: bool = False
    reads_structured_content: Optional[bool] = None


@dataclass(frozen=True)
class UpstreamPolicy:
    """Explicit authorization: only these upstream tools may be called, under these limits."""

    allowed_tools: FrozenSet[str] = frozenset()
    max_response_chars: int = 200_000
    max_arguments_chars: int = 20_000
    timeout_s: float = 30.0


@dataclass
class UpstreamResult:
    """What the upstream returned, typed. `is_error` and `error_code` come from the upstream, never from us."""

    content: List[Dict[str, Any]] = field(default_factory=list)
    structured: Optional[Any] = None
    is_error: bool = False
    error_code: Optional[str] = None


@dataclass
class MediationOutcome:
    """The protocol result plus what happened, so a caller can report it instead of guessing."""

    result: Dict[str, Any]
    action: str                     # no-op | replaced | refused | skipped
    reason: str
    upstream_calls: int
    mode: str
    host: str
    invocation_id: Optional[str] = None
    model_visible_chars_before: int = 0
    model_visible_chars_after: int = 0
    handle: Optional[str] = None
    redactions: int = 0
    injection_hits: int = 0

    @property
    def chars_saved(self) -> int:
        return self.model_visible_chars_before - self.model_visible_chars_after


def _text_of(content: Sequence[Dict[str, Any]]) -> str:
    return "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")


def _envelope_valid(result: UpstreamResult) -> Tuple[bool, str]:
    """Is the upstream result something this module can reason about? If not, it must be preserved, not rewritten."""
    if not isinstance(result.content, list):
        return False, "content_not_a_list"
    for part in result.content:
        if not isinstance(part, dict) or not isinstance(part.get("type"), str):
            return False, "part_not_typed"
        if part["type"] == "text" and not isinstance(part.get("text"), str):
            return False, "text_part_not_a_string"
        if part["type"] not in PASSTHROUGH_TYPES:
            return False, "unknown_part_type:" + part["type"]
    return True, "ok"


def to_protocol_result(result: UpstreamResult, *, protocol: str) -> Dict[str, Any]:
    """The wire shape for an upstream result, unmodified except for the fields the protocol requires."""
    out: Dict[str, Any] = {"content": [dict(p) for p in result.content], "isError": bool(result.is_error)}
    if result.structured is not None:
        out["structuredContent"] = result.structured
    if protocol == "2026-07-28":
        out["resultType"] = "complete"
    return out


def refusal(message: str, *, protocol: str) -> Dict[str, Any]:
    """Our own refusal, shaped as a protocol result. It is never dressed up as an upstream answer."""
    out: Dict[str, Any] = {"content": [{"type": "text", "text": message}], "isError": True}
    if protocol == "2026-07-28":
        out["resultType"] = "complete"
    return out


class Mediator:
    """One configured upstream, one policy, one mode. `upstream.call_tool(name, arguments, invocation_id)`."""

    def __init__(
        self,
        upstream: Any,
        policy: UpstreamPolicy,
        *,
        mode: str = "off",
        artifacts_dir: Optional[Path] = None,
        threshold_chars: int = 4000,
        redact: bool = True,
    ) -> None:
        if mode not in MODES:
            raise MediationError("mode must be one of " + ", ".join(MODES))
        if not hasattr(upstream, "call_tool"):
            raise MediationError("upstream must expose call_tool(name, arguments, invocation_id)")
        self.upstream = upstream
        self.policy = policy
        self.mode = mode
        self.artifacts_dir = Path(artifacts_dir) if artifacts_dir else None
        self.threshold_chars = threshold_chars
        self.redact = redact

    # -- preflight -------------------------------------------------------------------------------------------------
    def _preflight(self, name: str, arguments: Dict[str, Any]) -> Optional[str]:
        """A refusal reason, or None to proceed. Nothing here calls the upstream."""
        if not isinstance(name, str) or not name:
            return "tool name must be a non-empty string"
        if name not in self.policy.allowed_tools:
            return "upstream tool not authorized: " + name
        if not isinstance(arguments, dict):
            return "arguments must be an object"
        import json

        if len(json.dumps(arguments, ensure_ascii=False)) > self.policy.max_arguments_chars:
            return "arguments exceed %d characters" % self.policy.max_arguments_chars
        return None

    # -- the pipeline ----------------------------------------------------------------------------------------------
    def mediate(self, name: str, arguments: Dict[str, Any], host: HostContract) -> MediationOutcome:
        refusal_reason = self._preflight(name, arguments)
        if refusal_reason is not None:
            return MediationOutcome(result=refusal(refusal_reason, protocol=host.protocol), action="refused",
                                    reason=refusal_reason, upstream_calls=0, mode=self.mode, host=host.name)

        invocation_id = uuid.uuid4().hex
        # exactly once: one canonical call, one upstream invocation, no retry and no second attempt anywhere below.
        upstream_result = self.upstream.call_tool(name, dict(arguments), invocation_id)
        if not isinstance(upstream_result, UpstreamResult):
            # A broken upstream must not crash the server, and its answer cannot be typed, so it cannot be passed
            # through either. Report the contract violation; the caller sees it instead of an invented result.
            return MediationOutcome(result=refusal("upstream contract violation: result is not a typed envelope",
                                                  protocol=host.protocol),
                                    action="refused", reason="upstream_contract_violation", upstream_calls=1,
                                    mode=self.mode, host=host.name, invocation_id=invocation_id)

        before = len(_text_of(upstream_result.content))
        if self.mode == "off":
            return MediationOutcome(result=to_protocol_result(upstream_result, protocol=host.protocol), action="no-op",
                                    reason="mediation_off", upstream_calls=1, mode=self.mode, host=host.name,
                                    invocation_id=invocation_id, model_visible_chars_before=before,
                                    model_visible_chars_after=before)

        if len(_text_of(upstream_result.content)) > self.policy.max_response_chars:
            # The result is preserved as received and reported; truncating it would be a silent data loss.
            return MediationOutcome(result=to_protocol_result(upstream_result, protocol=host.protocol), action="no-op",
                                    reason="response_over_limit_preserved", upstream_calls=1, mode=self.mode,
                                    host=host.name, invocation_id=invocation_id,
                                    model_visible_chars_before=before, model_visible_chars_after=before)

        ok, why = _envelope_valid(upstream_result)
        if not ok:
            return MediationOutcome(result=to_protocol_result(upstream_result, protocol=host.protocol), action="no-op",
                                    reason="envelope_not_mediated:" + why, upstream_calls=1, mode=self.mode,
                                    host=host.name, invocation_id=invocation_id,
                                    model_visible_chars_before=before, model_visible_chars_after=before)

        # security: redaction applies to text parts only, and to error results too; status is never changed by it.
        redactions = 0
        content = [dict(p) for p in upstream_result.content]
        if self.redact:
            for part in content:
                if part.get("type") == "text":
                    r = redact_secrets(part["text"])
                    if r.count:
                        redactions += r.count
                        part["text"] = r.text
        injection_hits = 0
        try:
            from .injectscan import scan_text

            injection_hits = sum(scan_text(_text_of(content)).findings.values())
        except Exception:  # noqa: BLE001 - an advisory scan must not change the result
            injection_hits = 0

        secured = UpstreamResult(content=content, structured=upstream_result.structured,
                                 is_error=upstream_result.is_error, error_code=upstream_result.error_code)
        after_security = len(_text_of(secured.content))

        if upstream_result.is_error:
            # an error stays an error: no candidate is built for it, and the code is passed through
            return MediationOutcome(result=self._with_meta(to_protocol_result(secured, protocol=host.protocol),
                                                           host, invocation_id, "no-op", "upstream_error",
                                                           before, after_security, None, redactions, injection_hits),
                                    action="no-op", reason="upstream_error", upstream_calls=1, mode=self.mode,
                                    host=host.name, invocation_id=invocation_id, redactions=redactions,
                                    injection_hits=injection_hits, model_visible_chars_before=before,
                                    model_visible_chars_after=after_security)

        if not host.replacement_verified:
            # the host's contract has never been confirmed for this result class: preserve everything
            return MediationOutcome(result=self._with_meta(to_protocol_result(secured, protocol=host.protocol),
                                                           host, invocation_id, "no-op", "replacement_unverified",
                                                           before, after_security, None, redactions, injection_hits),
                                    action="no-op", reason="replacement_unverified", upstream_calls=1, mode=self.mode,
                                    host=host.name, invocation_id=invocation_id, redactions=redactions,
                                    injection_hits=injection_hits, model_visible_chars_before=before,
                                    model_visible_chars_after=after_security)

        # eligible candidate: compact the text parts, leave every other part and structuredContent exactly as is
        candidate_text, handle, changed = self._candidate(_text_of(secured.content))
        if not changed:
            return MediationOutcome(result=self._with_meta(to_protocol_result(secured, protocol=host.protocol),
                                                           host, invocation_id, "no-op", "no_gain", before,
                                                           after_security, None, redactions, injection_hits),
                                    action="no-op", reason="no_gain", upstream_calls=1, mode=self.mode,
                                    host=host.name, invocation_id=invocation_id, redactions=redactions,
                                    injection_hits=injection_hits, model_visible_chars_before=before,
                                    model_visible_chars_after=after_security)

        replaced: List[Dict[str, Any]] = []
        done = False
        for part in secured.content:
            if part.get("type") == "text" and not done:
                replaced.append({**part, "text": candidate_text})
                done = True
            elif part.get("type") == "text":
                replaced.append({**part, "text": ""})   # the remaining text parts fold into the one candidate
            else:
                replaced.append(part)
        final = UpstreamResult(content=replaced, structured=secured.structured, is_error=secured.is_error,
                               error_code=secured.error_code)
        after = len(_text_of(final.content))
        return MediationOutcome(result=self._with_meta(to_protocol_result(final, protocol=host.protocol), host,
                                                       invocation_id, "replaced", "candidate_accepted", before, after,
                                                       handle, redactions, injection_hits),
                                action="replaced", reason="candidate_accepted", upstream_calls=1, mode=self.mode,
                                host=host.name, invocation_id=invocation_id, handle=handle, redactions=redactions,
                                injection_hits=injection_hits, model_visible_chars_before=before,
                                model_visible_chars_after=after)

    def mediate_batch(self, calls: Sequence[Tuple[str, Dict[str, Any]]], host: HostContract) -> List[MediationOutcome]:
        """Each call in a batch passes the same preflight on its own; a refusal does not stop the others."""
        return [self.mediate(name, arguments, host) for name, arguments in calls]

    # -- helpers ---------------------------------------------------------------------------------------------------
    def _candidate(self, text: str) -> Tuple[str, Optional[str], bool]:
        """A shorter rendering of the text, or the text unchanged with `changed=False`."""
        if not text:
            return text, None, False
        res = compact_output(text, threshold_chars=self.threshold_chars, artifacts_dir=self.artifacts_dir,
                             pointer_mode="handle")
        if not res.was_compacted or res.final_chars >= res.original_chars:
            return text, None, False
        return res.text, res.handle, True

    @staticmethod
    def _with_meta(result: Dict[str, Any], host: HostContract, invocation_id: str, action: str, reason: str,
                   before: int, after: int, handle: Optional[str], redactions: int, injection_hits: int) -> Dict[str, Any]:
        meta = dict(result.get("_meta") or {})
        meta[META_KEY] = {
            "host": host.name,
            "protocol": host.protocol,
            "action": action,
            "reason": reason,
            "invocation_id": invocation_id,
            "model_visible_chars_before": before,
            "model_visible_chars_after": after,
            "handle": handle,
            "redactions": redactions,
            "injection_hits": injection_hits,
            "measure": "local characters; no provider token count",
        }
        out = dict(result)
        out["_meta"] = meta
        return out


def schema_overhead(tools: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """What a mediated tool list costs the model before any call, in mcpcost's characters/4 estimate.

    The mediated list exposes the upstream tools under their own names; this function exists to make the cost
    visible per tool and in total, and to fail loudly if a tool name is duplicated (a duplicate is paid twice).
    """
    names = [t.get("name") for t in tools if isinstance(t, dict)]
    duplicates = sorted({n for n in names if names.count(n) > 1 and isinstance(n, str)})
    per_tool = [measure_tool(t) for t in tools if isinstance(t, dict)]
    return {
        "tool_count": len(per_tool),
        "est_tokens_total": sum(t["tokens"] for t in per_tool),
        "est_tokens_description": sum(t["description_tokens"] for t in per_tool),
        "est_tokens_schema": sum(t["schema_tokens"] for t in per_tool),
        "per_tool": per_tool,
        "duplicate_names": duplicates,
        "measure": "characters/4 estimate from mcpcost; not a provider token count",
    }
