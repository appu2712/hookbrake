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
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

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


@dataclass
class Delivery:
    """One payload delivered to a session."""

    session_id: str
    content_hash: str
    chars: int
    command: str = ""
    sequence: int = 0
    at: float = field(default_factory=time.time)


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
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for entry in raw.get("deliveries", []):
            try:
                record = Delivery(entry["session_id"], entry["content_hash"], int(entry["chars"]),
                                  entry.get("command", ""), int(entry.get("sequence", 0)), float(entry.get("at", 0.0)))
            except (KeyError, TypeError, ValueError):
                continue
            self._records.setdefault(record.session_id, []).append((record, entry.get("text", "")))

    def save(self) -> None:
        payload = {"deliveries": [
            {"session_id": r.session_id, "content_hash": r.content_hash, "chars": r.chars, "command": r.command,
             "sequence": r.sequence, "at": r.at, "text": text}
            for records in self._records.values() for r, text in records]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def delivered(self, session_id: str) -> List[Tuple[Delivery, str]]:
        return list(self._records.get(session_id, ()))

    def record(self, session_id: str, text: str, command: str = "") -> Delivery:
        existing = self._records.setdefault(session_id, [])
        record = Delivery(session_id, content_hash(text), len(text), command, len(existing) + 1)
        existing.append((record, text[:self.TEXT_LIMIT]))
        if len(existing) > self.MAX_DELIVERIES:
            del existing[:len(existing) - self.MAX_DELIVERIES]
        return record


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


def apply(payload: str, session_id: str, config, store=None, command: str = "") -> Tuple[str, Decision]:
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
        deliveries.record(session_id, payload, command=command)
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
