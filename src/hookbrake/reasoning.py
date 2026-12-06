"""`hookbrake reasoning`: how much of a session's output was hidden reasoning.

Reads local session logs and reports reasoning tokens per session. Measures only; it changes nothing.

Sources (formats read defensively; unknown shapes are skipped and counted):
- Codex CLI rollout JSONL: event_msg / token_count events carry total_token_usage with
  reasoning_output_tokens (field names from openai/codex protocol.rs TokenUsage). The LAST total in a
  file is the session total. As in OpenAI usage, reasoning_output_tokens is treated as part of output_tokens.
- Claude Code JSONL: thinking text is not billed separately in the log, so reasoning is ESTIMATED from the
  characters of "thinking" blocks (characters / 4) against output_tokens from usage (last record per message id).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _iter(path: Path):
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _int(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _cwd(records: List[Dict[str, Any]]) -> str:
    for r in records:
        p = r.get("payload")
        if isinstance(p, dict) and isinstance(p.get("cwd"), str) and p["cwd"]:
            return p["cwd"]
        if isinstance(r.get("cwd"), str) and r["cwd"]:
            return r["cwd"]
    return ""


def _codex_session(records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    best = None
    efforts = set()
    for r in records:
        p = r.get("payload") if isinstance(r.get("payload"), dict) else None
        if p is None:
            continue
        if isinstance(p.get("effort"), str):
            efforts.add(p["effort"])
        if r.get("type") == "event_msg" and p.get("type") == "token_count":
            info = p.get("info")
            tot = info.get("total_token_usage") if isinstance(info, dict) else None
            if isinstance(tot, dict) and _int(tot.get("total_tokens")) >= (best or {}).get("total_tokens", -1):
                best = {"input_tokens": _int(tot.get("input_tokens")), "cached_input_tokens": _int(tot.get("cached_input_tokens")),
                        "output_tokens": _int(tot.get("output_tokens")), "reasoning_tokens": _int(tot.get("reasoning_output_tokens")),
                        "total_tokens": _int(tot.get("total_tokens"))}
    if best is None:
        return None
    best["agent"] = "codex"
    best["reasoning_basis"] = "reported"
    best["effort"] = ",".join(sorted(efforts)) if efforts else "not recorded"
    return best


def _claude_session(records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    per_msg: Dict[str, int] = {}
    think_chars = 0
    seen_think = set()
    inp = cached = 0
    for i, r in enumerate(records):
        msg = r.get("message")
        if not isinstance(msg, dict) or r.get("type") != "assistant":
            continue
        mid = str(msg.get("id") or f"row{i}")
        usage = msg.get("usage")
        if isinstance(usage, dict):
            per_msg[mid] = _int(usage.get("output_tokens"))
        content = msg.get("content")
        if isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "thinking" and isinstance(b.get("thinking"), str):
                    key = (mid, len(b["thinking"]), b["thinking"][:40])
                    if key not in seen_think:
                        seen_think.add(key)
                        think_chars += len(b["thinking"])
    if not per_msg:
        return None
    out = sum(per_msg.values())
    return {"agent": "claude", "input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out,
            "reasoning_tokens": min(out, think_chars // 4), "total_tokens": out, "reasoning_basis": "estimated (thinking characters / 4)",
            "effort": "not recorded"}


def scan(paths: List[Path]) -> Dict[str, Any]:
    files: List[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.rglob("*.jsonl")))
        elif p.is_file():
            files.append(p)
    sessions, skipped = [], 0
    for f in files:
        recs = list(_iter(f))
        s = _codex_session(recs) or _claude_session(recs)
        if s is None:
            skipped += 1
            continue
        s["file"] = str(f)
        s["cwd"] = _cwd(recs)
        s["reasoning_share"] = round(s["reasoning_tokens"] / s["output_tokens"], 3) if s["output_tokens"] else 0.0
        sessions.append(s)
    out_total = sum(s["output_tokens"] for s in sessions)
    rea_total = sum(s["reasoning_tokens"] for s in sessions)
    return {"sessions": sessions, "skipped_files": skipped, "output_tokens": out_total, "reasoning_tokens": rea_total,
            "reasoning_share": round(rea_total / out_total, 3) if out_total else 0.0}


def format_report(rep: Dict[str, Any]) -> str:
    lines = ["", "=== HookBrake reasoning-token report ===",
             f"  Sessions: {len(rep['sessions'])} (skipped {rep['skipped_files']} unreadable or unknown files)",
             f"  Output tokens: {rep['output_tokens']:,}, of which reasoning: {rep['reasoning_tokens']:,} ({rep['reasoning_share']:.0%})"]
    for s in rep["sessions"][:20]:
        lines.append(f"    {s['agent']:<7} output {s['output_tokens']:>9,}  reasoning {s['reasoning_tokens']:>9,} ({s['reasoning_share']:.0%}, {s['reasoning_basis']})  effort: {s['effort']}  {Path(s['file']).name}")
    lines.append("  Measure only. Whether a lower reasoning effort would give the same result is NOT tested here.")
    lines.append("")
    return "\n".join(lines)
