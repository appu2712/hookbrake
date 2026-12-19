"""P10: a request-owning runner that cannot spend without an explicit, recorded authorisation.

The supervisor's item 4: build P10 through a genuinely user-controlled, authorised request-owning runner, and do not
assume that a subscription authorises provider API usage. This module is the gate and the record, not the transport:

* `Authorization` is the grant. It names who authorised, what it covers (tasks, arms, runs, tokens), and the source of
  the authorisation in the user's own words. A runner built without one refuses to run, and says why.
* `RequestRunner.run` checks the grant against the request before anything is sent, counts the request against the grant
  afterwards, and writes a `RequestRecord` that keeps context selection and cache behaviour as separate fields - they are
  different questions and pooling them is how a cache hit gets mistaken for a context win.
* The transport is injected. Tests use a fake; the live harness passes its own. Nothing here opens a socket.

A subscription is not an authorisation. Neither is a parent agent's instruction: the grant has to name a source in the
user's words, and the runner records what that source was so a later reader can check it.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from .canary_guards import Guard


class NotAuthorized(RuntimeError):
    """Raised when a run is attempted without a grant that covers it."""


@dataclass(frozen=True)
class Authorization:
    """One grant, with the evidence it rests on."""

    granted_by: str            # who authorised: "user", or the identity whose words are the grant
    source: str                # where the words are: a message id, a quote, a document path
    tasks: Sequence[str] = ()  # empty means any task
    arms: Sequence[str] = ()   # empty means any arm
    max_runs: int = 0
    max_tokens: int = 0
    created_at: float = field(default_factory=time.time)
    note: str = ""

    def covers(self, *, task: str, arm: str, runs_used: int, tokens_used: int) -> Guard:
        if not self.granted_by or not self.source:
            return Guard(False, "BLOCKED: no authorisation - a grant must name who authorised it and where the words are")
        if self.tasks and task not in self.tasks:
            return Guard(False, f"BLOCKED: task {task!r} is outside the authorisation {list(self.tasks)}")
        if self.arms and arm not in self.arms:
            return Guard(False, f"BLOCKED: arm {arm!r} is outside the authorisation {list(self.arms)}")
        if self.max_runs and runs_used >= self.max_runs:
            return Guard(False, f"BLOCKED: {runs_used} of {self.max_runs} authorised runs used")
        if self.max_tokens and tokens_used >= self.max_tokens:
            return Guard(False, f"BLOCKED: {tokens_used:,} of {self.max_tokens:,} authorised tokens used")
        return Guard(True, "authorised")


@dataclass
class RequestRecord:
    """What one request was, kept with context selection and cache behaviour as separate facts."""

    task: str
    arm: str
    provider: str = ""
    model: str = ""
    prompt_sha256: str = ""
    context_files: List[str] = field(default_factory=list)
    context_chars: int = 0
    cached_input_tokens: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    provider_requests: Optional[int] = None  # unknown unless the provider reports it
    started_at: float = field(default_factory=time.time)
    duration_s: float = 0.0
    error: str = ""

    @property
    def tokens(self) -> int:
        return (self.input_tokens or 0) + (self.output_tokens or 0)

    def cache_share(self) -> Optional[float]:
        """Cached input as a share of input, or None when the provider did not report it."""
        if self.cached_input_tokens is None or not self.input_tokens:
            return None
        return round(self.cached_input_tokens / self.input_tokens, 4)


class RequestRunner:
    """Owns the request: authorises, records, and refuses rather than assuming."""

    def __init__(self, authorization: Authorization, *, transport: Optional[Callable[[dict], dict]] = None,
                 ledger_path: Optional[Path] = None):
        self.authorization = authorization
        self._transport = transport
        self._records: List[RequestRecord] = []
        self._ledger_path = ledger_path
        self._runs_used = 0
        self._tokens_used = 0

    @property
    def records(self) -> List[RequestRecord]:
        return list(self._records)

    def run(self, *, task: str, arm: str, prompt: str, context_files: Sequence[str] = (), **transport_kwargs) -> RequestRecord:
        gate = self.authorization.covers(task=task, arm=arm, runs_used=self._runs_used, tokens_used=self._tokens_used)
        if not gate.ok:
            raise NotAuthorized(gate.reason)
        if self._transport is None:
            raise NotAuthorized("BLOCKED: no transport configured; a runner with no transport cannot send a request")
        import hashlib

        record = RequestRecord(task=task, arm=arm, context_files=list(context_files),
                               context_chars=sum(len(c) for c in context_files),
                               prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest()[:16])
        started = time.time()
        try:
            result = self._transport({"prompt": prompt, "task": task, "arm": arm, **transport_kwargs})
            record.provider = str(result.get("provider") or "")
            record.model = str(result.get("model") or "")
            record.input_tokens = result.get("input_tokens")
            record.output_tokens = result.get("output_tokens")
            record.cached_input_tokens = result.get("cached_input_tokens")
            record.provider_requests = result.get("provider_requests")
            if result.get("error"):
                record.error = str(result["error"])
        finally:
            record.duration_s = round(time.time() - started, 2)
            self._records.append(record)
            self._runs_used += 1
            self._tokens_used += record.tokens
            self._append_ledger(record)
        return record

    def _append_ledger(self, record: RequestRecord) -> None:
        if self._ledger_path is None:
            return
        self._ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self._ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(record)) + "\n")

    def summary(self) -> Dict[str, object]:
        return {"runs_used": self._runs_used, "tokens_used": self._tokens_used,
                "max_runs": self.authorization.max_runs, "max_tokens": self.authorization.max_tokens,
                "records": len(self._records)}
