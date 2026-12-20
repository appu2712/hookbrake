"""Retroactive local session auditor for Claude Code, Codex CLI, and Gemini CLI logs."""

from __future__ import annotations

import difflib
import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .compactor import compact_output
from .config import HookBrakeConfig
from .redactor import redact_secrets
from .config import strict_redaction_enabled as _strict_redaction

_WRITE_NAMES = {"write", "edit", "multiedit", "apply_patch", "replace", "replace_file_content", "write_file", "write_to_file"}


@dataclass
class CacheBreakFinding:
    session_file: str
    turn_index: int
    reason: str
    detail: str
    diff_lines: List[str] = field(default_factory=list)


@dataclass
class LoopFinding:
    session_file: str
    tool_name: str
    repeats: int
    estimated_wasted_chars: int
    failed: int = 0
    unknown: int = 0
    kind: str = "confirmed_failure"


@dataclass
class AuditReport:
    sessions_scanned: int = 0
    tool_calls_scanned: int = 0
    oversized_outputs: int = 0
    original_output_chars: int = 0
    compacted_chars_saved: int = 0
    estimated_tokens_saved: int = 0
    secrets_exposed: int = 0
    secret_types: Dict[str, int] = field(default_factory=dict)
    stalled_loops: List[LoopFinding] = field(default_factory=list)
    cache_breaks: List[CacheBreakFinding] = field(default_factory=list)
    unreadable_usage_turns: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def discover_session_files(agent: str = "all", target_path: Optional[Path] = None) -> List[Tuple[str, Path]]:
    """Discover local JSONL session logs across Claude Code, Codex CLI, and Gemini CLI."""
    found: List[Tuple[str, Path]] = []
    if target_path is not None:
        if target_path.is_file():
            return [(agent if agent != "all" else "auto", target_path)]
        if target_path.is_dir():
            for p in sorted(target_path.rglob("*.jsonl")):
                found.append((agent if agent != "all" else "auto", p))
            return found
        return []

    home = Path.home()
    if agent in ("all", "claude"):
        claude_dir = home / ".claude" / "projects"
        if claude_dir.is_dir():
            for p in sorted(claude_dir.rglob("*.jsonl")):
                found.append(("claude", p))
    if agent in ("all", "codex"):
        codex_dir = home / ".codex" / "sessions"
        if codex_dir.is_dir():
            for p in sorted(codex_dir.rglob("*.jsonl")):
                found.append(("codex", p))
    if agent in ("all", "gemini"):
        gemini_dir = home / ".gemini"
        if gemini_dir.is_dir():
            for p in sorted(gemini_dir.rglob("*.jsonl")):
                found.append(("gemini", p))
    return found


def _compute_prefix_diff(prev_text: str, curr_text: str, prev_turn: int, curr_turn: int, max_lines: int = 12) -> List[str]:
    """Compute concise unified diff lines pinpointing where a prompt/system prefix changed."""
    raw_diff = list(
        difflib.unified_diff(
            prev_text.splitlines(),
            curr_text.splitlines(),
            fromfile=f"turn_{prev_turn}",
            tofile=f"turn_{curr_turn}",
            n=1,
            lineterm="",
        )
    )
    filtered = [ln for ln in raw_diff if not ln.startswith("--- ") and not ln.startswith("+++ ")]
    if len(filtered) > max_lines:
        return filtered[:max_lines] + [f"... ({len(filtered) - max_lines} more diff lines)"]
    return filtered


def _usage_int(value: Any) -> Optional[int]:
    """Token count from a log, or None when the log does not give a readable number.

    An explicit 0 is 0. An absent, null, boolean, negative or non-numeric value is unknown: the logs do not
    establish that an omitted count means zero, so it is never turned into one.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value < 0:
        return None  # checked before int(), which would turn -0.5 into 0
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n >= 0 else None  # a negative token count is impossible, so it is unknown


def _extract_claude_events(records: List[Dict[str, Any]], unreadable_usage: Optional[List[int]] = None) -> Tuple[List[Dict[str, Any]], List[Tuple[int, str, List[str]]]]:
    """Extract normalized tool interactions and prompt prefixes/cache telemetry from Claude JSONL."""
    calls: List[Dict[str, Any]] = []
    cache_breaks: List[Tuple[int, str, List[str]]] = []
    prev_cache_read: Optional[int] = 0
    prev_prefix_text: Optional[str] = None
    turn_idx = 0

    for rec in records:
        msg = rec.get("message")
        if not isinstance(msg, dict):
            continue

        # Capture any system / tools snapshot attached to the turn for exact prefix diffing
        prefix_parts: List[str] = []
        for key in ("system", "tools"):
            val = rec.get(key) if key in rec else msg.get(key)
            if val is not None:
                prefix_parts.append(val if isinstance(val, str) else json.dumps(val, indent=2, sort_keys=True))
        curr_prefix_text = "\n".join(prefix_parts) if prefix_parts else None

        usage = msg.get("usage")
        if isinstance(usage, dict):
            turn_idx += 1
            c_read = _usage_int(usage.get("cache_read_input_tokens"))
            c_create = _usage_int(usage.get("cache_creation_input_tokens"))
            counts_known = c_read is not None and c_create is not None
            if not counts_known and unreadable_usage is not None:
                unreadable_usage.append(turn_idx)
            prefix_changed = prev_prefix_text is not None and curr_prefix_text is not None and prev_prefix_text != curr_prefix_text
            # A malformed count is unknown, not zero: skip the token-drop inference for it and for the next turn.
            drop = (
                counts_known
                and prev_cache_read is not None
                and prev_cache_read > 2000
                and c_read < (prev_cache_read * 0.25)  # type: ignore[operator]
                and c_create > 1000  # type: ignore[operator]
            )
            if drop or prefix_changed:
                diff_lines: List[str] = []
                if prefix_changed and prev_prefix_text is not None and curr_prefix_text is not None:
                    diff_lines = _compute_prefix_diff(prev_prefix_text, curr_prefix_text, turn_idx - 1, turn_idx)
                    detail = f"Prefix modified before turn {turn_idx}"
                else:
                    detail = f"cache_read dropped {prev_cache_read:,} -> {c_read:,} while cache_creation spiked to {c_create:,}"
                    diff_lines = ["(no prefix diff recorded in turn log; likely TTL expiry or mid-history mutation)"]
                cache_breaks.append((turn_idx, detail, diff_lines))
            prev_cache_read = c_read
        elif prev_prefix_text is not None and curr_prefix_text is not None and prev_prefix_text != curr_prefix_text:
            turn_idx += 1
            diff_lines = _compute_prefix_diff(prev_prefix_text, curr_prefix_text, turn_idx - 1, turn_idx)
            cache_breaks.append((turn_idx, f"System/tools prefix modified at turn {turn_idx}", diff_lines))

        if curr_prefix_text is not None:
            prev_prefix_text = curr_prefix_text

        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "tool_use":
                calls.append(
                    {
                        "kind": "call",
                        "id": block.get("id"),
                        "name": str(block.get("name") or "unknown"),
                        "input": block.get("input") or {},
                    }
                )
            elif btype == "tool_result":
                raw_out = block.get("content")
                if isinstance(raw_out, list):
                    text = "\n".join(str(x.get("text", "")) for x in raw_out if isinstance(x, dict))
                else:
                    text = str(raw_out or "")
                calls.append({"kind": "result", "id": block.get("tool_use_id"), "output": text, "status": "error" if block.get("is_error") is True else ("ok" if block.get("is_error") is False else "unknown")})
    return calls, cache_breaks


def _extract_codex_events(records: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Tuple[int, str, List[str]]]]:
    """Extract tool interactions and prefix-break line diffs from Codex rollout JSONL logs."""
    calls: List[Dict[str, Any]] = []
    cache_breaks: List[Tuple[int, str, List[str]]] = []
    prev_prefix: Optional[str] = None
    turn_idx = 0

    for rec in records:
        rtype = rec.get("type")
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else rec
        # Check prefix continuity across session_meta, turn_context, and system messages
        is_system_payload = isinstance(payload, dict) and payload.get("role") == "system"
        if rtype in ("session_meta", "turn_context") or rec.get("role") == "system" or is_system_payload:
            turn_idx += 1
            instr = payload.get("instructions") if isinstance(payload, dict) else None
            content_val = payload.get("content") if (isinstance(payload, dict) and is_system_payload) else None
            if isinstance(instr, str):
                sys_txt = instr
            elif isinstance(content_val, str):
                sys_txt = content_val
            else:
                sys_txt = json.dumps(payload, indent=2, sort_keys=True)
            if prev_prefix is not None and sys_txt != prev_prefix:
                diff_lines = _compute_prefix_diff(prev_prefix, sys_txt, turn_idx - 1, turn_idx)
                detail = _first_diff_line(prev_prefix, sys_txt)
                cache_breaks.append((turn_idx, f"System/prefix diverged ({detail})", diff_lines))
            prev_prefix = sys_txt

        item_type = payload.get("type") if isinstance(payload, dict) else None
        if item_type in ("function_call", "local_shell_call") or "tool_name" in payload:
            raw_args = payload.get("arguments") or payload.get("action") or payload.get("tool_input") or {}
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args)
                except json.JSONDecodeError:
                    raw_args = {"raw": raw_args}
            calls.append(
                {
                    "kind": "call",
                    "id": payload.get("call_id"),
                    "name": str(payload.get("name") or payload.get("tool_name") or item_type),
                    "input": raw_args,
                }
            )
        elif item_type in ("function_call_output", "local_shell_call_output") or "output" in payload:
            calls.append({"kind": "result", "id": payload.get("call_id"), "output": str(payload.get("output") or ""), "status": _codex_status(payload)})

    return calls, cache_breaks


def _codex_status(payload: Dict[str, Any]) -> str:
    """ok / error from a recorded exit code, else unknown (never guessed from the text)."""
    meta = payload.get("metadata")
    out = payload.get("output")
    if not isinstance(meta, dict) and isinstance(out, str):
        try:
            parsed = json.loads(out)
            meta = parsed.get("metadata") if isinstance(parsed, dict) else None
        except ValueError:
            meta = None
    code = meta.get("exit_code") if isinstance(meta, dict) else None
    if isinstance(code, int) and not isinstance(code, bool):
        return "ok" if code == 0 else "error"
    return "unknown"


_SUCCESS_REPEAT_REPORT = 20


def _hashable(value: Any) -> bool:
    try:
        hash(value)
    except TypeError:
        return False
    return True


def _link_outcomes(events: List[Dict[str, Any]]) -> None:
    """Give each call the outcome of its own result: by recorded id when both sides have one,
    otherwise by arrival order among calls without an id (a call that has an id but no result never takes an id-less result). Calls with no result stay unknown.
    An id that is ambiguous gives "unknown" for every call that uses it, and no call takes a guessed result: the id is on
    more than one call, or on results that disagree (a corrupt or merged log can repeat ids; neither the first nor the last
    result is picked). An id that cannot be hashed (a list or dict in a corrupt or merged log, also nested) cannot be
    matched to anything: its call stays unknown, and neither it nor its result joins the id-less pairing, so corrupt data
    cannot produce a known status for a call and cannot shift the pairing of legitimate id-less calls."""
    results_by_id: Dict[Any, List[str]] = {}
    calls_by_id: Dict[Any, int] = {}
    for ev in events:
        if ev.get("id") is None or not _hashable(ev["id"]):
            continue
        if ev["kind"] == "result":
            results_by_id.setdefault(ev["id"], []).append(ev["status"])
        elif ev["kind"] == "call":
            calls_by_id[ev["id"]] = calls_by_id.get(ev["id"], 0) + 1
    by_id = {i: sts[0] for i, sts in results_by_id.items() if len(set(sts)) == 1 and calls_by_id.get(i, 0) <= 1}
    anon_calls = [ev for ev in events if ev["kind"] == "call" and ev.get("id") is None]
    anon_results = [ev for ev in events if ev["kind"] == "result" and (ev.get("id") is None)]
    for ev in events:
        if ev["kind"] == "call":
            cid = ev.get("id")
            ev["status"] = by_id.get(cid, "unknown") if cid is not None and _hashable(cid) else "unknown"
    for call, res in zip(anon_calls, anon_results):
        call["status"] = res["status"]


def _first_diff_line(a: str, b: str) -> str:
    for idx, (la, lb) in enumerate(zip(a.splitlines(), b.splitlines()), start=1):
        if la != lb:
            return f"line {idx}: '{la[:40]}' -> '{lb[:40]}'"
    return "prefix length changed"


def _audit_single_file(path: Path, agent_hint: str, config: HookBrakeConfig, report: AuditReport) -> None:
    records: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        records.append(obj)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return

    if not records:
        return

    report.sessions_scanned += 1

    # Auto-detect log shape
    sample = records[0]
    if agent_hint == "codex" or "payload" in sample or sample.get("type") in ("session_meta", "response_item"):
        events, breaks = _extract_codex_events(records)
    else:
        unreadable: List[int] = []
        events, breaks = _extract_claude_events(records, unreadable)
        report.unreadable_usage_turns += len(unreadable)
        if not events and not breaks:
            events, breaks = _extract_codex_events(records)

    for turn_idx, detail, diff_lines in breaks:
        report.cache_breaks.append(
            CacheBreakFinding(
                session_file=str(path),
                turn_index=turn_idx,
                reason="prompt_cache_break",
                detail=detail,
                diff_lines=diff_lines,
            )
        )

    # Walk calls and results to find loops (consecutive retries + A<->B ping-pong), bloat, and exposed secrets
    last_call_sig: Optional[Tuple[str, str]] = None
    streak = 0
    streak_chars = 0
    streak_status: List[str] = []
    prev_out_len = 0
    non_write_window: List[Tuple[Tuple[str, str], int]] = []
    ping_pong_reported = False

    def _flush_ping_pong() -> None:
        nonlocal ping_pong_reported
        if ping_pong_reported and len(non_write_window) >= config.max_ping_pong_cycles:
            return
        if len(non_write_window) >= config.max_ping_pong_cycles:
            tail = non_write_window[-config.max_ping_pong_cycles :]
            sigs = [s for s, _ in tail]
            if len(set(sigs)) == 2 and all(sigs[i] != sigs[i + 1] for i in range(len(sigs) - 1)):
                wasted = sum(c for _, c in tail[2:])
                report.stalled_loops.append(
                    LoopFinding(str(path), f"{sigs[0][0]}<->{sigs[1][0]}", len(tail), wasted)
                )
                ping_pong_reported = True

    def _flush_streak() -> None:
        # Count only the run before the first known success, as the runtime does: a run that exited 0 ends the failure streak.
        if last_call_sig is None:
            return
        st = list(streak_status)
        runs: List[List[str]] = [[]]
        for x in st:
            if x == "ok":
                runs.append([])  # a known success ends the failure streak; later failures start a new one
            else:
                runs[-1].append(x)
        for run in runs:
            if len(run) >= config.max_identical_retries:
                kind = "confirmed_failure" if run.count("error") else "unknown_result"
                report.stalled_loops.append(
                    LoopFinding(str(path), last_call_sig[0], len(run), streak_chars, run.count("error"), run.count("unknown"), kind)
                )
        oks = st.count("ok")
        if oks >= _SUCCESS_REPEAT_REPORT:  # counts only calls with a recorded success
            report.stalled_loops.append(
                LoopFinding(str(path), last_call_sig[0], oks, streak_chars, 0, 0, "successful_repeat")
            )

    _link_outcomes(events)

    for ev in events:
        if ev["kind"] == "call":
            report.tool_calls_scanned += 1
            tname = ev["name"]
            args_str = json.dumps(ev["input"], sort_keys=True, default=str)
            sig = (tname.lower(), hashlib.sha256(args_str.encode("utf-8")).hexdigest()[:12])

            if tname.lower() in _WRITE_NAMES:
                # An edit resets zero-progress streak & ping-pong state
                _flush_streak()
                last_call_sig = None
                streak = 0
                streak_chars = 0
                streak_status = []
                non_write_window.clear()
                ping_pong_reported = False
            elif sig == last_call_sig:
                streak += 1
                streak_status.append(ev.get("status", "unknown"))
                streak_chars += len(args_str) + prev_out_len
                non_write_window.append((sig, len(args_str) + prev_out_len))
            else:
                _flush_streak()
                last_call_sig = sig
                streak = 1
                streak_chars = 0
                streak_status = [ev.get("status", "unknown")]
                non_write_window.append((sig, len(args_str) + prev_out_len))
                _flush_ping_pong()
        elif ev["kind"] == "result":
            out_txt = ev["output"]
            prev_out_len = len(out_txt)
            report.original_output_chars += len(out_txt)

            # Check secrets
            red = redact_secrets(out_txt, strict=_strict_redaction(config))
            if red.count > 0:
                report.secrets_exposed += red.count
                for kind in red.types_found:
                    report.secret_types[kind] = report.secret_types.get(kind, 0) + 1

            # Check compaction savings (pure in-memory, artifacts_dir=None)
            comp = compact_output(out_txt, threshold_chars=config.compact_threshold_chars, artifacts_dir=None, min_input_chars=config.compact_min_input_chars)
            if comp.was_compacted:
                report.oversized_outputs += 1
                report.compacted_chars_saved += comp.chars_saved
                report.estimated_tokens_saved += comp.chars_saved // 4

    _flush_streak()


def audit_sessions(
    agent: str = "all",
    target_path: Optional[Path] = None,
    config: Optional[HookBrakeConfig] = None,
) -> AuditReport:
    """Audit historical local coding-agent sessions for loop waste, bloat, cache breaks, and exposed secrets."""
    cfg = config or HookBrakeConfig()
    report = AuditReport()
    files = discover_session_files(agent=agent, target_path=target_path)
    for agent_hint, fp in files:
        _audit_single_file(fp, agent_hint, cfg, report)
    return report
