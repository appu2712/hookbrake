"""Section 4: provider usage collectors.

Two jobs, and the second matters as much as the first.

**Count cumulative counters once.** Claude, Codex and Gemini all report session-cumulative totals somewhere: the
rollout `total_token_usage` block, the headless `stats` block, the status-line context window. Reading such a record
twice and adding it twice inflates the very number the net-benefit controller is supposed to trust, so cumulative
records go through `CumulativeLedger`, which returns the increment since the last observation of that same counter
and returns zero for a re-read of an unchanged record. A counter that goes backwards is a new session or a reset,
and is counted as the new record rather than as a negative increment.

**Say how each contract was verified.** A contract written from documentation, on a host that cannot be installed in
this environment, is `documented-unverified`. It is not `FIXED_TESTED` and it is not a claim that the fields exist.
`HOST_CONTRACTS` records, per host, the surface, the field names read, what the contract was checked against, and
what wiring it would need. An unverified contract is treated as unknown at the point of use, never as working.

Nothing here invents a number. A field the source does not report stays `None`, and an aggregate that includes an
unknown carries the unknown (`usage.Usage` owns that rule).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from .usage import Usage, UNKNOWN, _soft_int

STATUS_VERIFIED = "verified"
STATUS_DOCUMENTED_UNVERIFIED = "documented-unverified"


@dataclass(frozen=True)
class HostContract:
    host: str
    surface: str
    url: str
    fields: Tuple[str, ...]
    checked_against: str
    status: str
    wiring: str
    cumulative: bool


# Checked 13 Dec 2026 against the documentation below only. No host binary was available in this environment, so
# none of these has been exercised against a live session: the status says so, and the controller must treat an
# unverified contract's output as unknown rather than as measured usage.
HOST_CONTRACTS: Dict[str, HostContract] = {
    "claude": HostContract(
        host="claude",
        surface="status line command JSON (stdin), context_window block",
        url="https://code.claude.com/docs/en/statusline",
        fields=("context_window.used_tokens", "context_window.total_tokens"),
        checked_against="documentation only, 13 Dec 2026; no host binary or account in this environment",
        status=STATUS_DOCUMENTED_UNVERIFIED,
        wiring=("install a statusLine command that appends the JSON to a per-session file; the collector reads that "
                "file. The status line reports the context window, not a per-request billed breakdown, so fresh "
                "versus cached input stays unknown from this surface alone"),
        cumulative=True,
    ),
    "codex": HostContract(
        host="codex",
        surface="`codex exec --json` per-turn Usage events; rollout total_token_usage for cumulative",
        url="https://raw.githubusercontent.com/openai/codex/main/codex-rs/exec/src/exec_events.rs",
        fields=("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens",
                "reasoning_output_tokens"),
        checked_against="documentation and the published exec_events.rs, 13 Dec 2026; not run against a live binary",
        status=STATUS_DOCUMENTED_UNVERIFIED,
        wiring=("run the wrapped command through `codex exec --json` and parse the JSONL stream; per-turn Usage is a "
                "delta already, the rollout total is cumulative and must go through the ledger"),
        cumulative=True,
    ),
    "gemini": HostContract(
        host="gemini",
        surface="gemini-cli headless `--output-format json` stats block",
        url="https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/headless.md",
        fields=("stats.models.*.tokens.input", "stats.models.*.tokens.cached", "stats.models.*.tokens.output"),
        checked_against="documentation only, 13 Dec 2026; not run against a live binary",
        status=STATUS_DOCUMENTED_UNVERIFIED,
        wiring="headless mode with JSON output; the stats block is per run and cumulative within it",
        cumulative=True,
    ),
}

_COUNTERS = ("fresh_input", "cache_read", "cache_write", "output", "reasoning")


@dataclass(frozen=True)
class CumulativeSnapshot:
    """One reading of a cumulative counter. `session_key` names the counter, not the reading."""

    session_key: str
    fresh_input: Optional[int] = None
    cache_read: Optional[int] = None
    cache_write: Optional[int] = None
    output: Optional[int] = None
    reasoning: Optional[int] = None

    def values(self) -> Dict[str, Optional[int]]:
        return {name: getattr(self, name) for name in _COUNTERS}


def _coverage(values: Dict[str, Optional[int]]) -> str:
    billed = (values["fresh_input"], values["cache_read"], values["cache_write"], values["output"])
    if all(v is not None for v in billed):
        return "complete"
    if all(v is None for v in billed):
        return "unknown"
    return "partial"


def _usage(values: Dict[str, Optional[int]], source: str = "provider") -> Usage:
    total = None
    if all(v is not None for v in values.values()):
        total = sum(values.values())  # type: ignore[arg-type]
    return Usage(fresh_input=values["fresh_input"], cache_read=values["cache_read"],
                 cache_write=values["cache_write"], output=values["output"], reasoning=values["reasoning"],
                 total=total, source=source, coverage=_coverage(values))


class CumulativeLedger:
    """Turns successive readings of a cumulative counter into increments, counting each reading once."""

    def __init__(self) -> None:
        self._last: Dict[str, Dict[str, Optional[int]]] = {}

    def observe(self, snapshot: CumulativeSnapshot) -> Tuple[Usage, str]:
        """(increment since the last reading, why). Re-reading an unchanged record returns zeros, not the total."""
        current = snapshot.values()
        previous = self._last.get(snapshot.session_key)
        if previous is None:
            self._last[snapshot.session_key] = current
            return _usage(current), "first observation"
        if all(current[name] == previous[name] for name in _COUNTERS):
            zeros = {name: 0 for name in _COUNTERS}
            return _usage(zeros), "duplicate observation"
        went_backwards = any(
            current[name] is not None and previous[name] is not None and current[name] < previous[name]  # type: ignore[operator]
            for name in _COUNTERS
        )
        self._last[snapshot.session_key] = current
        if went_backwards:
            # A new session or a reset counter: the whole reading is new usage, and it is not a negative increment.
            return _usage(current), "counter reset"
        delta: Dict[str, Optional[int]] = {}
        for name in _COUNTERS:
            a, b = previous[name], current[name]
            delta[name] = None if a is None or b is None else b - a  # type: ignore[operator]
        return _usage(delta), "increment"


# ------------------------------------------------------------------ per-host parsers


def from_codex_turn(event: Dict[str, Any]) -> Usage:
    """Usage from one `codex exec --json` turn. `input_tokens` is inclusive of the cached part, so it is split."""
    if not isinstance(event, dict):
        return UNKNOWN
    usage = event.get("usage") if isinstance(event.get("usage"), dict) else event
    fresh = _soft_int(usage.get("input_tokens"))
    cached = _soft_int(usage.get("cached_input_tokens"))
    if fresh is not None and cached is not None:
        fresh = max(0, fresh - cached)
    values = {
        "fresh_input": fresh,
        "cache_read": cached,
        "cache_write": _soft_int(usage.get("cache_write_input_tokens")),
        "output": _soft_int(usage.get("output_tokens")),
        "reasoning": _soft_int(usage.get("reasoning_output_tokens")),
    }
    return _usage(values)


def from_claude_statusline(payload: Dict[str, Any]) -> Usage:
    """Usage from the Claude Code status line JSON. Only the context window is reported, so the split stays unknown."""
    if not isinstance(payload, dict):
        return UNKNOWN
    window = payload.get("context_window") if isinstance(payload.get("context_window"), dict) else {}
    used = _soft_int(window.get("used_tokens"))
    total_window = _soft_int(window.get("total_tokens"))
    values = {"fresh_input": None, "cache_read": None, "cache_write": None, "output": None, "reasoning": None}
    usage = _usage(values, source="log")
    if used is None:
        return usage
    # `total` carries what the surface actually reports; the billed split is not available here, so the record is
    # coverage-unknown and can never be priced.
    _ = total_window
    return Usage(fresh_input=None, cache_read=None, cache_write=None, output=None, reasoning=None,
                 total=used, source="log", coverage="unknown")


def from_gemini_stats(stats: Dict[str, Any]) -> Usage:
    """Usage from the gemini-cli headless `stats` block, summed across the models it reports."""
    if not isinstance(stats, dict):
        return UNKNOWN
    models = stats.get("models") if isinstance(stats.get("models"), dict) else {}
    totals = {"input": 0, "cached": 0, "output": 0}
    seen = {k: False for k in totals}
    for entry in models.values():
        tokens = entry.get("tokens") if isinstance(entry, dict) else None
        if not isinstance(tokens, dict):
            continue
        for name in totals:
            value = _soft_int(tokens.get(name))
            if value is not None:
                totals[name] += value
                seen[name] = True
    fresh = totals["input"] - totals["cached"] if seen["input"] and seen["cached"] else None
    values = {
        "fresh_input": fresh,
        "cache_read": totals["cached"] if seen["cached"] else None,
        "cache_write": None,
        "output": totals["output"] if seen["output"] else None,
        "reasoning": None,
    }
    return _usage(values)


# ------------------------------------------------------------------ transcript ingestion


def ingest_claude_transcript(lines) -> Tuple[Usage, str]:
    """Usage from Claude Code transcript records (JSONL lines or dicts).

    Usage appears only on `assistant` records and carries `input_tokens`, `output_tokens`, `cache_read_input_tokens`
    and `cache_creation_input_tokens`, so the fresh-versus-cached split IS available here; the status line was the
    wrong surface for it, not a missing capability.

    The trap: one reply is written under more than one `uuid` while keeping a single `message.id`, and the usage
    figures are repeated on every copy, so summing records overstates the total. Replies are therefore deduplicated
    by `message.id`, and a record with no `message.id` is counted once by its own line index rather than skipped.
    """
    import json as _json

    seen: set = set()
    total: Optional[Usage] = None
    counted = 0
    duplicates = 0
    for index, raw in enumerate(lines):
        record = raw
        if isinstance(raw, str):
            raw = raw.strip()
            if not raw:
                continue
            try:
                record = _json.loads(raw)
            except ValueError:
                continue
        if not isinstance(record, dict) or record.get("type") != "assistant":
            continue
        message = record.get("message") if isinstance(record.get("message"), dict) else {}
        usage = message.get("usage") if isinstance(message.get("usage"), dict) else None
        if not isinstance(usage, dict):
            continue
        key = message.get("id") or f"line-{index}"
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        piece = from_claude_usage_block(usage)
        total = piece if total is None else total.merged(piece)
        counted += 1
    note = f"{counted} replies counted, {duplicates} duplicate copies skipped by message.id"
    return (total if total is not None else UNKNOWN), note


def from_claude_usage_block(usage: Dict[str, Any]) -> Usage:
    """One assistant `message.usage` block, with the cache-creation split left where the provider put it."""
    fresh = _soft_int(usage.get("input_tokens"))
    cache_read = _soft_int(usage.get("cache_read_input_tokens"))
    cache_write = _soft_int(usage.get("cache_creation_input_tokens"))
    out = _soft_int(usage.get("output_tokens"))
    values = {"fresh_input": fresh, "cache_read": cache_read, "cache_write": cache_write,
              "output": out, "reasoning": None}
    return _usage(values, source="log")


def ingest_codex_jsonl(lines) -> Tuple[Usage, str]:
    """Usage from `codex exec --json` events. Per-turn `Usage` is already a delta, so it is summed, not ledgered."""
    import json as _json

    total: Optional[Usage] = None
    turns = 0
    cumulative_ledger = CumulativeLedger()
    for index, raw in enumerate(lines):
        if isinstance(raw, str):
            raw = raw.strip()
            if not raw:
                continue
            try:
                raw = _json.loads(raw)
            except ValueError:
                continue
        if not isinstance(raw, dict):
            continue
        payload = raw.get("msg") if isinstance(raw.get("msg"), dict) else raw
        kind = str(payload.get("type") or raw.get("type") or "")
        if "token_count" in kind and isinstance(payload.get("total_token_usage"), dict):
            # A cumulative block: only the increment since the last one is new usage.
            block = payload["total_token_usage"]
            _raw_in = _soft_int(block.get("input_tokens"))
            _cached = _soft_int(block.get("cached_input_tokens"))
            # Codex's input_tokens is inclusive of cached_input_tokens, cumulative block or not, so it is split
            # here too; otherwise the fresh count double counts everything the cache served.
            _fresh = None if (_raw_in is None or _cached is None) else max(0, _raw_in - _cached)
            snap = CumulativeSnapshot(
                session_key="codex-total",
                fresh_input=_fresh,
                cache_read=_cached,
                cache_write=_soft_int(block.get("cache_write_input_tokens")),
                output=_soft_int(block.get("output_tokens")),
                reasoning=_soft_int(block.get("reasoning_output_tokens")),
            )
            piece, _why = cumulative_ledger.observe(snap)
            total = piece if total is None else total.merged(piece)
            turns += 1
            continue
        if isinstance(payload.get("usage"), dict) or "input_tokens" in payload:
            piece = from_codex_turn(payload)
            total = piece if total is None else total.merged(piece)
            turns += 1
    return (total if total is not None else UNKNOWN), f"{turns} usage records"


@dataclass(frozen=True)
class Reconciliation:
    """What "reconciled" means, split so that the absence of a bill cannot block the check that proves a collector.

    `reported_usage`: the collector's total for one recorded session against the provider's own reported usage for
    that same session, read from a surface that exists (a transcript, a status line, a headless JSON block). This is
    the check that proves the collector, and it is checkable today.
    `bill`: the collector's total against the provider's bill. Only meaningful on API-billed usage; on a flat-rate
    subscription plan there is no per-token bill, so this stays blocked with its requirement stated rather than
    quietly skipped.
    """

    name: str
    status: str          # "checkable" | "blocked"
    needs: str
    blocked_by: str = ""


RECONCILIATION: Dict[str, Reconciliation] = {
    "reported_usage": Reconciliation(
        name="reported_usage",
        status="checkable",
        needs=("one recorded session plus the provider's own usage output for that same session; the collector's "
               "total must equal it, with any difference explained term by term"),
    ),
    "bill": Reconciliation(
        name="bill",
        status="blocked",
        needs="an API-billed session and the provider's invoice line for it",
        blocked_by=("flat-rate subscription usage has no per-token bill to reconcile against; this check needs "
                    "API-billed usage, so it stays blocked until one exists"),
    ),
}


def from_gemini_run_file(path) -> Tuple[Usage, str]:
    """Usage from a `gemini --output-format json` run file, plus a note on what the block did and did not report.

    The stats block is on stdout, so the caller has to redirect it to a file; there is no log we can read afterwards.
    Per-model token counts are summed. A run that reports no token fields stays unknown rather than zero.
    """
    import json as _json
    from pathlib import Path as _Path

    raw = _Path(path).read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return UNKNOWN, "empty gemini run file"
    payload = None
    # `--output-format json` is one object; `stream-json` is JSONL, where the stats arrive on a later event.
    try:
        payload = _json.loads(raw)
    except ValueError:
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                candidate = _json.loads(line)
            except ValueError:
                continue
            if isinstance(candidate, dict) and isinstance(candidate.get("stats"), dict):
                payload = candidate
    if not isinstance(payload, dict):
        return UNKNOWN, "no JSON object in the gemini run file"
    stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
    usage = from_gemini_stats(stats)
    models = stats.get("models") if isinstance(stats.get("models"), dict) else {}
    note = f"stats block with {len(models)} model entries"
    if usage.coverage == "unknown":
        note += "; no token fields found, so usage stays unknown"
    return usage, note
