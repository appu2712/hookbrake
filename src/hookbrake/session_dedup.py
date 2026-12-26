"""Session-level deduplication: what has already been delivered to *this* session, and whether a reference is safe.

The rule that shapes the module: a reference is only worth making when the host's context contract and the recovery
mechanism make it safe, and when they do not, the original output is retained. A reference to content the model can no
longer see is worse than the content itself, because it costs a turn to discover.

So the decision here is conservative by construction:

* identity is a stable content hash plus a session identity; an unknown session identity means no deduplication,
  because "probably the same session" is not an identity;
* the categories are kept apart (identical, changed, similar-but-distinct, repeated source read, repeated diagnostic
  event, previously delivered metadata), because they call for different answers;
* a reference is only emitted when the host contract declares reference support, a verified recovery route, and
  tolerance of truncation and compaction; otherwise the original is emitted;
* a rerun is never suppressed. Identical output from a rerun is reported as a rerun, not hidden, because the agent
  asked for it again on purpose;
* there is no cache of results: the store holds what was delivered, and every decision re-reads the content it was
  given. Nothing is served from an earlier answer.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .owneronly import restrict_to_owner

IDENTICAL = "identical"
CHANGED = "changed"
SIMILAR = "similar-but-distinct"
SOURCE_READ = "repeated-source-read"
DIAGNOSTIC = "repeated-diagnostic-event"
METADATA = "previously-delivered-metadata"

REFERENCE = "reference"
EMIT_ORIGINAL = "emit-original"

# A similarity above this is "similar but distinct": the same content with a difference that matters. It is reported
# and never turned into a reference, because the difference is the part the agent needs.
SIMILAR_THRESHOLD = 0.80

_SOURCE_CMD = re.compile(r"\b(?:cat|head|tail|sed|rg|grep|awk|less|more|bat|nl|view)\b")
_DIAGNOSTIC_RX = re.compile(r"(?:FAILED|ERROR|error:|Traceback|assert|panicked at|\[E\d+\])")


@dataclass(frozen=True)
class HostContract:
    """What the host promises about content it has already been given.

    Every field defaults to the conservative answer. A host that has not been observed keeping earlier content
    indefinitely, recovering a reference, and surviving truncation gets no references at all.
    """

    supports_references: bool = False
    recovery_verified: bool = False
    tolerates_truncation: bool = False
    retains_delivered_content: bool = False

    @property
    def references_are_safe(self) -> bool:
        return (self.supports_references and self.recovery_verified and self.tolerates_truncation
                and self.retains_delivered_content)


# -- content exposure (06.2) -------------------------------------------------------------------------------------
#: The payload is in the model's context and the host has said so, or we delivered it and nothing has evicted it.
AVAILABLE = "available"
#: The host does not expose whether earlier content remains accessible. This is the default, and it is not a yes.
UNKNOWN = "unknown"
#: The content was evicted, truncated away or pruned. The record survives; the reference does not.
UNAVAILABLE = "unavailable"

#: How an availability status was arrived at. Never silently promoted to "host_reported".
BASIS_HOST = "host_reported"
BASIS_ASSUMED = "assumed-from-delivery"
BASIS_LOCAL = "local-evidence"

#: What actually reached the model, as opposed to what ran.
REP_FULL = "full"
REP_COMPACTED = "compacted"
REP_REFERENCE = "reference"


@dataclass
class Delivery:
    """One content exposure: not "this command ran", but "this representation reached the model".

    The distinction is the point of 06.2. A command running tells us a file was read; it does not tell us the model saw
    it, and the same hash of a source file establishes nothing on its own. A record exists only when this path actually
    delivered bytes, and it says which bytes: the representation that went out, the event that produced it, the
    operation contract, the session/request/turn, the source and policy versions, whether recovery is still possible,
    and whether the earlier content is still available - with `UNKNOWN` as the honest default when the host does not
    say.
    """

    session_id: str
    content_hash: str
    chars: int
    command: str = ""
    sequence: int = 0
    at: float = field(default_factory=time.time)
    # -- exposure (06.2)
    exposure_id: str = ""
    event_ids: Tuple[str, ...] = ()
    producer: str = ""                     # what produced the content: "wrapper", "hook", "mcp"
    operation_contract: str = ""           # the operation as recorded, e.g. "Bash: pytest -q"
    representation: str = REP_FULL         # what actually reached the model
    request_id: str = ""
    turn: int = 0
    availability: str = UNKNOWN
    availability_basis: str = BASIS_ASSUMED
    source_version: str = ""
    policy_version: str = ""
    recovery: str = ""                     # the recovery route (artifact handle) when one exists
    unknown_or_pruned: bool = True         # true until the host says otherwise

    def __post_init__(self) -> None:
        if not self.exposure_id:
            self.exposure_id = "hb-x-" + hashlib.sha256(
                f"{self.session_id}\x1f{self.content_hash}\x1f{self.sequence}".encode("utf-8")).hexdigest()[:16]

    @property
    def usable_for_reference(self) -> bool:
        """A reference is only usable when the earlier content is known to still be there.

        `UNKNOWN` is not a yes: a reference to content the model may no longer have costs a turn to discover, so an
        unproven availability emits the original instead. Recovery is checked separately by the host contract.
        """
        return self.availability == AVAILABLE

    def describe(self) -> Dict[str, object]:
        """The auditable record, safe to log: no path, no account, no raw host id."""
        return {
            "exposure": self.exposure_id,
            "session": self.session_id,
            "hash": self.content_hash[:16],
            "chars": self.chars,
            "producer": self.producer,
            "operation": self.operation_contract or self.command,
            "representation": self.representation,
            "event_ids": list(self.event_ids),
            "request": self.request_id,
            "turn": self.turn,
            "availability": self.availability,
            "availability_basis": self.availability_basis,
            "source_version": self.source_version,
            "policy_version": self.policy_version,
            "recovery": self.recovery,
            "unknown_or_pruned": self.unknown_or_pruned,
        }


def content_hash(text: str) -> str:
    """Stable identity for content: the bytes as delivered, with line endings normalised."""
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalised.encode("utf-8", "replace")).hexdigest()


def _shingles(text: str, size: int = 5) -> set:
    words = re.findall(r"\S+", text)
    if len(words) < size:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i:i + size]) for i in range(len(words) - size + 1)}


def similarity(a: str, b: str) -> float:
    """Jaccard similarity over word shingles: cheap, deterministic, and good enough to separate the two cases."""
    sa, sb = _shingles(a), _shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def classify(text: str, previous: Sequence[Tuple[Delivery, str]], command: str = "") -> Tuple[str, Optional[Delivery]]:
    """Which kind of repeat this is, and the earlier delivery it repeats when there is one.

    `previous` carries the earlier payload text as well as its record, because similarity cannot be judged from a
    hash alone and the module refuses to guess.
    """
    if not previous:
        return CHANGED, None
    digest = content_hash(text)
    for record, earlier in previous:
        if record.content_hash == digest:
            if _SOURCE_CMD.search(command or record.command or ""):
                return SOURCE_READ, record
            if _DIAGNOSTIC_RX.search(text):
                return DIAGNOSTIC, record
            if len(text) < 200:
                return METADATA, record
            return IDENTICAL, record
    best, best_score = None, 0.0
    for record, earlier in previous:
        score = similarity(text, earlier)
        if score > best_score:
            best, best_score = record, score
    if best is not None and best_score >= SIMILAR_THRESHOLD:
        return SIMILAR, best
    return CHANGED, None


@dataclass
class Decision:
    kind: str
    action: str
    payload: str
    reference_for: Optional[str] = None
    reason: str = ""

    @property
    def saved_chars(self) -> int:
        return 0 if self.action == EMIT_ORIGINAL else max(0, len(self.payload))


class SessionStore:
    """What a session has already been given. Not a result cache: it never answers a question, it only remembers."""

    # A session's history is bounded: the last MAX_DELIVERIES payloads, each kept up to TEXT_LIMIT characters for
    # similarity. Older entries are dropped rather than growing the file without limit.
    MAX_DELIVERIES = 200
    TEXT_LIMIT = 20_000

    def __init__(self, path: Path):
        self.path = Path(path)
        self._records: Dict[str, List[Tuple[Delivery, str]]] = {}
        # content_hash -> the redacted text, so a payload delivered repeatedly is redacted once for the file.
        self._redacted: Dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for entry in raw.get("deliveries", []):
            try:
                record = Delivery(entry["session_id"], entry["content_hash"], int(entry["chars"]),
                                  entry.get("command", ""), int(entry.get("sequence", 0)), float(entry.get("at", 0.0)),
                                  exposure_id=str(entry.get("exposure_id") or ""),
                                  event_ids=tuple(entry.get("event_ids") or ()),
                                  producer=str(entry.get("producer") or ""),
                                  operation_contract=str(entry.get("operation_contract") or ""),
                                  representation=str(entry.get("representation") or REP_FULL),
                                  request_id=str(entry.get("request_id") or ""),
                                  turn=int(entry.get("turn") or 0),
                                  availability=str(entry.get("availability") or UNKNOWN),
                                  availability_basis=str(entry.get("availability_basis") or BASIS_ASSUMED),
                                  source_version=str(entry.get("source_version") or ""),
                                  policy_version=str(entry.get("policy_version") or ""),
                                  recovery=str(entry.get("recovery") or ""),
                                  unknown_or_pruned=bool(entry.get("unknown_or_pruned", True)))
            except (KeyError, TypeError, ValueError):
                continue
            self._records.setdefault(record.session_id, []).append((record, entry.get("text", "")))

    def _stored_text(self, record, text: str) -> str:
        """The text as it may be written to disk: redacted once per distinct payload.

        This file is a local record of what was delivered, and what was delivered may contain a secret that the
        host's own output carried. The in-memory copy stays as it arrived, so a duplicate comparison sees the
        same bytes the model saw; the copy that lands on disk is redacted. Cached by content hash so a session
        that delivers the same payload repeatedly pays for it once.
        """
        from .redactor import redact_secrets

        cached = self._redacted.get(record.content_hash)
        if cached is None:
            cached = redact_secrets(text, strict=True).text
            self._redacted[record.content_hash] = cached
        return cached

    def _stored_command(self, command: str) -> str:
        """The command line as it may be written to disk: redacted.

        A command line is a place a secret is passed - `export GITHUB_TOKEN=ghp_...`, `psql postgres://u:p@h/db` -
        and this file keeps the command with the payload so a delivery can be recognised later. The stored copy
        is redacted for the same reason the payload is.
        """
        from .redactor import redact_secrets

        return redact_secrets(command or "", strict=True).text if command else command

    def save(self) -> None:
        payload = {"version": 2, "deliveries": [
            {"session_id": r.session_id, "content_hash": r.content_hash, "chars": r.chars,
             "command": self._stored_command(r.command),
             "sequence": r.sequence, "at": r.at, "text": self._stored_text(r, text),
             "exposure_id": r.exposure_id, "event_ids": list(r.event_ids), "producer": r.producer,
             "operation_contract": self._stored_command(r.operation_contract),
             "representation": r.representation,
             "request_id": r.request_id, "turn": r.turn, "availability": r.availability,
             "availability_basis": r.availability_basis, "source_version": r.source_version,
             "policy_version": r.policy_version, "recovery": r.recovery, "unknown_or_pruned": r.unknown_or_pruned}
            for records in self._records.values() for r, text in records]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            # The record holds what the session delivered. Owner-only before it is moved into place,
            # so the file is never readable by another account, not even for the length of a rename.
            restrict_to_owner(tmp)
            tmp.replace(self.path)
        except OSError:
            pass

    def delivered(self, session_id: str) -> List[Tuple[Delivery, str]]:
        return list(self._records.get(session_id, ()))

    def record(self, session_id: str, text: str, command: str = "", *, event_ids: Sequence[str] = (),
               producer: str = "", operation_contract: str = "", representation: str = REP_FULL,
               request_id: str = "", turn: int = 0, source_version: str = "", policy_version: str = "",
               recovery: str = "", availability: str = UNKNOWN, availability_basis: str = BASIS_ASSUMED) -> Delivery:
        """Record that this representation reached the model. Availability is `UNKNOWN` unless a caller proves it."""
        existing = self._records.setdefault(session_id, [])
        record = Delivery(session_id, content_hash(text), len(text), command, len(existing) + 1,
                          event_ids=tuple(event_ids), producer=producer,
                          operation_contract=operation_contract or command, representation=representation,
                          request_id=request_id, turn=turn, availability=availability,
                          availability_basis=availability_basis, source_version=source_version,
                          policy_version=policy_version, recovery=recovery,
                          unknown_or_pruned=(availability != AVAILABLE))
        existing.append((record, text[:self.TEXT_LIMIT]))
        if len(existing) > self.MAX_DELIVERIES:
            del existing[:len(existing) - self.MAX_DELIVERIES]
        return record

    def exposures(self, session_id: str) -> List[Delivery]:
        """Every exposure this session recorded, in order. The audit surface for a delivery."""
        return [r for r, _text in self._records.get(session_id, ())]

    def mark_unavailable(self, session_id: str, exposure_id: str, availability: str = UNAVAILABLE,
                         basis: str = BASIS_LOCAL) -> bool:
        """Record that an earlier exposure is no longer available. The record itself is never deleted.

        The obligation to retain the facts survives eviction: the hash, sizes, producer, operation and versions stay,
        and only the availability changes, so a later reference can be declined for the right reason.
        """
        for record, _text in self._records.get(session_id, ()):
            if record.exposure_id == exposure_id:
                record.availability = availability
                record.availability_basis = basis
                record.unknown_or_pruned = True
                return True
        return False


def decide(text: str, session_id: Optional[str], store: Optional[SessionStore], contract: HostContract,
           command: str = "") -> Decision:
    """Whether to emit a reference or the original. Conservative: anything uncertain emits the original."""
    if not session_id:
        return Decision(CHANGED, EMIT_ORIGINAL, text, reason="no reliable session identity")
    if store is None:
        return Decision(CHANGED, EMIT_ORIGINAL, text, reason="no delivery history for this session")
    kind, earlier = classify(text, store.delivered(session_id), command=command)
    if earlier is None:
        return Decision(kind, EMIT_ORIGINAL, text, reason="content has not been delivered in this session")
    if not contract.references_are_safe:
        return Decision(kind, EMIT_ORIGINAL, text,
                        reason="the host contract does not make a reference safe (references, recovery, truncation "
                               "tolerance and retention are all required)")
    if kind in (SIMILAR, CHANGED):
        return Decision(kind, EMIT_ORIGINAL, text, reason="the content differs from what was delivered")
    if not earlier.usable_for_reference:
        # 06.2: the earlier content's availability is unknown or it was pruned. A reference would send the model to
        # something that may no longer be there, so the original goes out and the reason names the availability.
        return Decision(kind, EMIT_ORIGINAL, text,
                        reason=f"the earlier delivery's availability is {earlier.availability} "
                               f"({earlier.availability_basis}), so a reference is not safe")
    if kind == SOURCE_READ:
        # A repeat read is the agent checking whether the file changed; the reference must say so, and must not claim
        # the content is unchanged without having compared it (it was compared: the hash matched).
        return Decision(kind, REFERENCE,
                        f"[hookbrake: identical to the source read delivered earlier in this session "
                        f"(delivery {earlier.sequence}, {earlier.chars:,} chars); retrieve it if the file may have "
                        f"changed]", reference_for=earlier.content_hash,
                        reason="identical source read already delivered and the host supports references")
    if kind == DIAGNOSTIC:
        return Decision(kind, REFERENCE,
                        f"[hookbrake: the same diagnostic events were delivered earlier in this session "
                        f"(delivery {earlier.sequence}); a rerun was requested and is not suppressed]",
                        reference_for=earlier.content_hash,
                        reason="identical diagnostic events already delivered and the host supports references")
    return Decision(kind, REFERENCE,
                    f"[hookbrake: identical to the payload delivered earlier in this session "
                    f"(delivery {earlier.sequence}, {earlier.chars:,} chars)]",
                    reference_for=earlier.content_hash,
                    reason="identical payload already delivered and the host supports references")


def apply(payload: str, session_id: str, config, store=None, command: str = "", *, event_ids: Sequence[str] = (),
          producer: str = "", representation: str = REP_FULL, request_id: str = "", turn: int = 0,
          source_version: str = "", policy_version: str = "", recovery: str = "") -> Tuple[str, Decision]:
    """Record a delivery and return what to emit: a reference when the host contract allows one, else the payload.

    This is the one place the wrapper and the hook path both call, so the gate cannot drift between them. Every
    failure inside it returns the payload unchanged: deduplication must never be the reason output is lost.
    """
    if not payload or not getattr(config, "session_dedup", True):
        return payload, Decision(CHANGED, EMIT_ORIGINAL, payload, reason="deduplication disabled")
    try:
        store_path = Path(getattr(config, "home_dir")) / "session-deliveries.json"
        deliveries = SessionStore(store_path)
        contract = HostContract(
            supports_references=bool(getattr(config, "host_reference_support", False)),
            recovery_verified=bool(getattr(config, "host_recovery_verified", False)),
            tolerates_truncation=bool(getattr(config, "host_truncation_tolerant", False)),
            retains_delivered_content=bool(getattr(config, "host_retains_delivered", False)),
        )
        decision = decide(payload, session_id, deliveries, contract, command=command)
        # The host contract's retention statement is the only evidence of availability this product has. When the host
        # has not said it keeps earlier content, the exposure is recorded as UNKNOWN rather than assumed available.
        availability = AVAILABLE if contract.retains_delivered_content else UNKNOWN
        basis = BASIS_HOST if contract.retains_delivered_content else BASIS_ASSUMED
        emitted = decision.payload if decision.action == REFERENCE else payload
        deliveries.record(session_id, payload, command=command, event_ids=event_ids, producer=producer,
                          representation=(REP_REFERENCE if decision.action == REFERENCE else representation),
                          request_id=request_id, turn=turn, source_version=source_version,
                          policy_version=policy_version, recovery=recovery, availability=availability,
                          availability_basis=basis)
        del emitted
        deliveries.save()
    except Exception:  # noqa: BLE001 - a dedup failure must cost nothing
        return payload, Decision(CHANGED, EMIT_ORIGINAL, payload, reason="deduplication unavailable")
    if store is not None:
        try:
            if decision.action == REFERENCE:
                store.record_metric(session_id=session_id, event_type="session_dedup_reference",
                                    chars_saved=len(payload) - len(decision.payload),
                                    reason=f"{decision.kind}: {decision.reason}")
            elif decision.kind != CHANGED:
                store.record_metric(session_id=session_id, event_type="session_dedup_declined",
                                    chars_saved=0, reason=f"{decision.kind}: {decision.reason}")
        except Exception:  # noqa: BLE001
            pass
    if decision.action == REFERENCE:
        return decision.payload, decision
    return payload, decision
