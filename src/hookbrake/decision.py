"""The decision record: one typed row per decision, with the directive's field set (sixth directive, 5.3).

The record exists so that a decision can be audited without reading the payload: what was captured, what the security
layer did, what the model was shown, which basis admitted it, and what is simply unknown. Unknown is `None` and is
never written as zero, because a zero is a measurement and an absence is not.

Every field below appears in every record. A field a path cannot fill stays `None` with its reason in
`unknown_fields`, so a reader can tell "nothing to report" from "nobody filled this in".
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 1

# The complete field set, in the directive's order. A test holds this list and the dataclass together.
FIELDS = (
    "schema_version", "decision_id", "project_scope", "session_scope", "operation_id", "host", "host_version",
    "mode", "capability_contract_id", "config_hash", "parser_schema_version", "strategy_id",
    "capture_bytes", "raw_stdout_bytes", "raw_stderr_bytes",
    "security_action", "security_notice_chars",
    "baseline_visible_bytes", "selected_visible_bytes", "signed_net_bytes",
    "baseline_local_tokens", "selected_local_tokens", "signed_local_delta", "token_count_basis",
    "artifact_ref", "verification_status", "verification_reasons",
    "admission_basis", "decline_reason", "actual_action",
    "rendered_hash", "duration_ms", "memory_limit_flags", "provider_usage_reference",
)


@dataclass
class DecisionRecord:
    schema_version: int = SCHEMA_VERSION
    decision_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    project_scope: Optional[str] = None
    session_scope: Optional[str] = None
    operation_id: Optional[str] = None
    host: Optional[str] = None
    host_version: Optional[str] = None
    mode: Optional[str] = None
    capability_contract_id: Optional[str] = None
    config_hash: Optional[str] = None
    parser_schema_version: Optional[str] = None
    strategy_id: Optional[str] = None
    capture_bytes: Optional[int] = None
    raw_stdout_bytes: Optional[int] = None
    raw_stderr_bytes: Optional[int] = None
    security_action: Optional[str] = None
    security_notice_chars: Optional[int] = None
    baseline_visible_bytes: Optional[int] = None
    selected_visible_bytes: Optional[int] = None
    signed_net_bytes: Optional[int] = None
    baseline_local_tokens: Optional[int] = None
    selected_local_tokens: Optional[int] = None
    signed_local_delta: Optional[int] = None
    token_count_basis: Optional[str] = None
    artifact_ref: Optional[str] = None
    verification_status: Optional[str] = None
    verification_reasons: Optional[str] = None
    admission_basis: Optional[str] = None
    decline_reason: Optional[str] = None
    actual_action: Optional[str] = None
    rendered_hash: Optional[str] = None
    duration_ms: Optional[float] = None
    memory_limit_flags: Optional[str] = None
    provider_usage_reference: Optional[str] = None

    def unknown_fields(self) -> List[str]:
        return [f for f in FIELDS if getattr(self, f) is None]

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        missing = set(data) - set(FIELDS)
        if missing:  # a field added to the dataclass and not to FIELDS would be invisible to the completeness test
            raise RuntimeError(f"decision record has fields outside the schema: {sorted(missing)}")
        data["unknown_fields"] = self.unknown_fields()
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)


def rendered_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8", "surrogatepass")).hexdigest()


def config_hash(config: Any) -> Optional[str]:
    """A stable digest of the settings that changed the decision, or None when they cannot be read."""
    try:
        items = sorted((k, str(v)) for k, v in vars(config).items() if not k.startswith("_"))
    except TypeError:
        return None
    return hashlib.sha256(json.dumps(items).encode("utf-8")).hexdigest()[:16]


def for_hook(*, host: str, mode: str, baseline: str, selected: Optional[str], notes: str,
             security_action: str, secrets: int, action: str, channel: str, delivery: str,
             strategy: str, basis: str, artifact_id: Optional[str], duration_ms: Optional[float],
             session: Optional[str], config: Any = None, host_version: Optional[str] = None) -> DecisionRecord:
    """Build the record for one post-tool hook decision.

    `selected` is what the model will see, or None when the host cannot be given a replacement; in that case the
    baseline stands and the signed net is the cost of the note text alone.
    """
    visible = baseline if selected is None else selected
    rec = DecisionRecord(
        project_scope=None,  # the hook envelope carries a cwd, not a resolved project identity
        session_scope=session,
        operation_id=None,
        host=host,
        host_version=host_version,
        mode=mode,
        capability_contract_id=f"{host}:post_tool:{channel or 'none'}",
        config_hash=config_hash(config),
        parser_schema_version=None,  # the compactor does not version its parsers in the record yet
        strategy_id=strategy,
        capture_bytes=len(baseline.encode("utf-8", "surrogatepass")),
        raw_stdout_bytes=None,       # the hook envelope gives text, not the child's byte counts
        raw_stderr_bytes=None,
        security_action=security_action,
        security_notice_chars=len(notes),
        baseline_visible_bytes=len(baseline.encode("utf-8", "surrogatepass")),
        selected_visible_bytes=len(visible.encode("utf-8", "surrogatepass")),
        signed_net_bytes=len(baseline) - len(visible) - (len(notes) if action != "deny-for-security" else 0),
        baseline_local_tokens=None,  # no tokenizer on this path: a character count is not a token count
        selected_local_tokens=None,
        signed_local_delta=None,
        token_count_basis="characters-only",
        artifact_ref=artifact_id,
        verification_status=None,
        verification_reasons=None,
        admission_basis=basis,
        decline_reason=None if action != "passthrough" else f"no replacement channel on {host}",
        actual_action=action,
        rendered_hash=rendered_hash(visible),
        duration_ms=duration_ms,
        memory_limit_flags=None,
        provider_usage_reference=None,  # no provider usage is reachable from a hook
    )
    rec.security_action = security_action if secrets else "none"
    return rec


def for_candidate(record: Dict[str, Any], *, host: str, mode: str, session: Optional[str] = None,
                  artifact_id: Optional[str] = None, config: Any = None,
                  verification: Optional[str] = None) -> DecisionRecord:
    """Build a record from the wrapper's candidate dict, so both paths speak the same schema."""
    net = record.get("net_chars")
    rec = DecisionRecord(
        session_scope=session,
        host=host,
        mode=mode,
        capability_contract_id=f"{host}:{mode}",
        config_hash=config_hash(config),
        strategy_id=record.get("candidate"),
        capture_bytes=None,
        security_action="redacted" if record.get("security_chars") else "none",
        security_notice_chars=record.get("security_chars") or None,
        baseline_visible_bytes=None,
        selected_visible_bytes=None,
        signed_net_bytes=net,
        token_count_basis=record.get("admission_basis"),
        artifact_ref=artifact_id,
        verification_status=verification,
        admission_basis=record.get("admission_basis"),
        actual_action="replace" if (net or 0) > 0 else "passthrough",
        rendered_hash=None,
        # Unknown is null, never the string "none": a reader must not have to know our vocabulary to tell an
        # absence from a value.
        provider_usage_reference=(None if record.get("provider_usage_tokens") is None
                                  else str(record.get("provider_usage_tokens"))),
    )
    return rec
