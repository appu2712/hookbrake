"""Replay an agent session transcript and compute how much output compression could have saved.

Two ceilings are reported:

- zero ceiling: every tool output removed entirely. This is the absolute upper bound and would
  break the task, so it only bounds what any compressor could ever do on this workload.
- measured ceiling: every recorded tool output is run through HookBrake's compactor and the real
  per-output reduction is summed. This is what HookBrake's wrap could actually have saved here.

Both are weighted by re-reads: an output produced before model call N is re-read from cache by
every later call, so each token saved is worth one uncached read plus one cached read per
subsequent call. Character counts are turned into tokens with a 4 chars/token estimate; the
report says so wherever that estimate is used.

The point of the command is a go/no-go check before running savings benchmarks: if the measured
ceiling on a workload is a few percent, no number of paired runs on that workload shape can show
a compression saving, and the report names the cost components that dominate instead.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

from .compactor import compact_output

from .units import CHARS_PER_TOKEN  # one definition, in units.py
_SPIKE_FLOOR_TOKENS = 8000
_SPIKE_FACTOR = 3.0
def compact_floor_chars(config=None) -> int:
    """The length at which the runtime actually starts compacting an output (HB-09).

    `compact_output` passes anything at or under `max(compact_min_input_chars, digest_min_chars)` through
    unchanged, and both default to 10,000. This module used to count an output as oversized from 4,000 characters,
    so every output between 4,000 and 10,000 was counted as savings the user could get and cannot: the ceiling
    report overstated what compaction would recover, on the default config, by the size of that band.
    """
    if config is None:
        from .config import HookBrakeConfig
        config = HookBrakeConfig()
    return max(int(config.compact_min_input_chars), int(config.digest_min_chars))


def _tok(value: Any) -> Optional[int]:
    """Token count from a log, or None when the log does not give a readable number.

    An absent, null, boolean, negative or non-numeric value is unknown, never zero.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value < 0:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n >= 0 else None


@dataclass
class _Call:
    uncached: int
    cache_read: Optional[int]
    output: Optional[int]
    thinking: Optional[int]


@dataclass
class _ToolOut:
    name: str
    text: str


@dataclass
class CeilingReport:
    path: str
    source_format: str
    calls: int = 0
    calls_with_partial_usage: int = 0
    uncached_input_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0
    tools_advertised: Optional[int] = None
    tools_used: Dict[str, int] = field(default_factory=dict)
    tool_outputs: int = 0
    tool_output_chars: int = 0
    oversized_outputs: int = 0
    compact_floor_chars: int = 0
    first_call_input_tokens: Optional[int] = None
    fixed_block_reread_est: Optional[int] = None
    spike_calls: List[int] = field(default_factory=list)
    spike_excess_token_est: int = 0
    zero_ceiling_token_est: int = 0
    zero_ceiling_pct: float = 0.0
    measured_ceiling_token_est: int = 0
    measured_ceiling_pct: float = 0.0
    dominant_costs: List[str] = field(default_factory=list)
    verdict: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _load_records(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # tolerate truncated or partial lines
            if isinstance(rec, dict):
                records.append(rec)
    return records


def _detect_format(records: List[Dict[str, Any]]) -> str:
    for rec in records:
        if rec.get("event") in ("init", "step_update", "result"):
            return "antigravity"
        if isinstance(rec.get("message"), dict):
            return "claude"
    raise ValueError("unsupported log format: expected Antigravity or Claude Code JSONL")


def _parse_antigravity(records: List[Dict[str, Any]]) -> Tuple[Optional[int], List[Tuple[str, Any]]]:
    tools_advertised: Optional[int] = None
    events: List[Tuple[str, Any]] = []
    for rec in records:
        ev = rec.get("event")
        if ev == "init":
            init = rec.get("init")
            if isinstance(init, dict) and isinstance(init.get("tools"), list):
                tools_advertised = len(init["tools"])
        elif ev == "step_update":
            su = rec.get("step_update")
            if not isinstance(su, dict):
                continue
            st = su.get("step_type")
            if st == "agent_response" and isinstance(su.get("usage"), dict):
                u = su["usage"]
                uncached = _tok(u.get("input_tokens"))
                if uncached is None:
                    continue
                events.append(("call", _Call(uncached, _tok(u.get("cache_read_tokens")), _tok(u.get("output_tokens")), _tok(u.get("thinking_tokens")))))
            elif st == "tool" and "duration_seconds" in su:
                ti = su.get("tool_info")
                if not isinstance(ti, dict):
                    continue
                out = ti.get("output")
                if not isinstance(out, str):
                    out = "" if out is None else str(out)
                name = str(ti.get("name") or su.get("tool_name") or "unknown")
                events.append(("tool", _ToolOut(name, out)))
    return tools_advertised, events


def _parse_claude(records: List[Dict[str, Any]]) -> Tuple[Optional[int], List[Tuple[str, Any]]]:
    events: List[Tuple[str, Any]] = []
    for rec in records:
        msg = rec.get("message")
        if not isinstance(msg, dict):
            continue
        usage = msg.get("usage")
        if isinstance(usage, dict):
            inp = _tok(usage.get("input_tokens"))
            created = _tok(usage.get("cache_creation_input_tokens"))
            cache_read = _tok(usage.get("cache_read_input_tokens"))
            out = _tok(usage.get("output_tokens"))
            if inp is not None or created is not None:
                uncached = (inp or 0) + (created or 0)
                events.append(("call", _Call(uncached, cache_read, out, None)))
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            raw = block.get("content")
            if isinstance(raw, list):
                text = "\n".join(str(x.get("text", "")) for x in raw if isinstance(x, dict))
            else:
                text = "" if raw is None else str(raw)
            events.append(("tool", _ToolOut("tool_result", text)))
    return None, events


def analyze_transcript(path: Path, config=None) -> CeilingReport:
    """Replay one transcript file and compute its compression ceilings.

    `config` is the config the ceiling is measured against: what counts as oversized depends on the compaction
    floor the runtime uses, so a report made with the default config and a run with a lowered floor do not agree.
    """
    floor = compact_floor_chars(config)
    records = _load_records(path)
    fmt = _detect_format(records)
    if fmt == "antigravity":
        tools_advertised, events = _parse_antigravity(records)
    else:
        tools_advertised, events = _parse_claude(records)

    report = CeilingReport(path=str(path), source_format=fmt, tools_advertised=tools_advertised,
                           compact_floor_chars=floor)
    calls: List[_Call] = []
    for kind, payload in events:
        if kind == "call":
            calls.append(payload)
        else:
            report.tool_outputs += 1
            report.tool_output_chars += len(payload.text)
            report.tools_used[payload.name] = report.tools_used.get(payload.name, 0) + 1
            if len(payload.text) >= floor:
                report.oversized_outputs += 1

    report.calls = len(calls)
    partial = 0
    thinking_known = False
    for c in calls:
        report.uncached_input_tokens += c.uncached
        if c.cache_read is None or c.output is None:
            partial += 1
        report.cache_read_tokens += c.cache_read or 0
        report.output_tokens += c.output or 0
        if c.thinking is not None:
            report.thinking_tokens += c.thinking
            thinking_known = True
    report.calls_with_partial_usage = partial
    report.total_tokens = report.uncached_input_tokens + report.cache_read_tokens + report.output_tokens

    if calls:
        report.first_call_input_tokens = calls[0].uncached
        if len(calls) > 1:
            report.fixed_block_reread_est = calls[0].uncached * (len(calls) - 1)

    # Large uncached spikes after the first call: new-content bursts (e.g. a batch of file
    # reads landing) or cache re-bills after a prefix break. The log alone cannot tell the two
    # apart, so the report names both possibilities.
    if len(calls) >= 3:
        rest = [c.uncached for c in calls[1:]]
        med = median(rest)
        threshold = max(_SPIKE_FLOOR_TOKENS, _SPIKE_FACTOR * med)
        for idx, c in enumerate(calls):
            if idx > 0 and c.uncached > threshold:
                report.spike_calls.append(idx + 1)
                report.spike_excess_token_est += c.uncached - int(med)

    # Ceilings, weighted by re-reads: an output produced before call N is re-read from cache by
    # every later call.
    call_positions = [i for i, (kind, _) in enumerate(events) if kind == "call"]
    zero_est = 0.0
    measured_est = 0.0
    for i, (kind, payload) in enumerate(events):
        if kind != "tool":
            continue
        out: _ToolOut = payload
        weight = 1 + sum(1 for cp in call_positions if cp > i)
        zero_est += (len(out.text) / CHARS_PER_TOKEN) * weight
        res = compact_output(out.text)
        saved = len(out.text) - len(res.text)
        if saved > 0:
            measured_est += (saved / CHARS_PER_TOKEN) * weight
    report.zero_ceiling_token_est = int(zero_est)
    report.measured_ceiling_token_est = int(measured_est)
    if report.total_tokens > 0:
        report.zero_ceiling_pct = round(100.0 * report.zero_ceiling_token_est / report.total_tokens, 1)
        report.measured_ceiling_pct = round(100.0 * report.measured_ceiling_token_est / report.total_tokens, 1)

    # Dominant costs, largest first, so the verdict can point at the real levers.
    components: List[Tuple[int, str]] = []
    if report.fixed_block_reread_est:
        components.append((report.fixed_block_reread_est, "fixed per-call block (system prompt, tool schemas, task) re-read every call"))
    components.append((report.cache_read_tokens - (report.fixed_block_reread_est or 0), "transcript growth re-read from cache (file contents, model replies, tool outputs accumulating)"))
    if report.spike_excess_token_est:
        components.append((report.spike_excess_token_est, "large uncached spikes (new-content bursts or cache re-bills)"))
    components.append((report.output_tokens + report.thinking_tokens, "model output" + (" and thinking" if thinking_known else "")))
    components.append((int(report.tool_output_chars / CHARS_PER_TOKEN), "tool outputs (first read, est)"))
    report.dominant_costs = [label for _, label in sorted(components, key=lambda kv: kv[0], reverse=True)[:3]]

    pct = report.measured_ceiling_pct
    if pct < 2.0:
        report.verdict = (
            f"Compression cannot measurably save on this workload shape (measured ceiling {pct}%). "
            "Do not run savings benchmarks on it; the dominant costs above are the real levers."
        )
    elif pct < 10.0:
        report.verdict = (
            f"Compression is marginal on this workload (measured ceiling {pct}%). "
            "A saving this small needs many paired runs to distinguish from run-to-run noise."
        )
    else:
        report.verdict = (
            f"Compression-friendly workload (measured ceiling {pct}%). "
            "Paired benchmarks on this workload shape can show a saving."
        )
    return report
