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

from . import usage as usage_mod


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
                u = usage_mod.from_codex_total(tot)
                best = {"input_tokens": u.fresh_input, "cached_input_tokens": u.cache_read,
                        "cache_write_tokens": u.cache_write, "output_tokens": u.output,
                        "reasoning_tokens": u.reasoning, "total_tokens": u.total,
                        "coverage": u.coverage, "usage": u.as_dict()}
    if best is None:
        return None
    best["agent"] = "codex"
    best["reasoning_basis"] = "reported"
    best["effort"] = ",".join(sorted(efforts)) if efforts else "not recorded"
    return best


def _claude_session(records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    per_msg: Dict[str, Any] = {}
    think_chars = 0
    seen_think = set()
    for i, r in enumerate(records):
        msg = r.get("message")
        if not isinstance(msg, dict) or r.get("type") != "assistant":
            continue
        mid = str(msg.get("id") or f"row{i}")
        block = msg.get("usage")
        if isinstance(block, dict):
            per_msg[mid] = usage_mod.from_claude_usage(block)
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
    agg = None
    for u in per_msg.values():
        agg = u if agg is None else agg.merged(u)
    out = agg.output
    # The thinking-character estimate is only usable when the output count is known; otherwise it is unknown too.
    reasoning = min(out, think_chars // 4) if out is not None else None
    return {"agent": "claude", "input_tokens": agg.fresh_input, "cached_input_tokens": agg.cache_read,
            "cache_write_tokens": agg.cache_write, "output_tokens": out, "reasoning_tokens": reasoning,
            "total_tokens": agg.total, "coverage": agg.coverage, "usage": agg.as_dict(),
            "reasoning_basis": "estimated (thinking characters / 4)", "effort": "not recorded"}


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
        s.setdefault("coverage", "unknown")
        out = s.get("output_tokens")
        rea = s.get("reasoning_tokens")
        s["reasoning_share"] = round(rea / out, 3) if (out and rea is not None) else None
        sessions.append(s)

    def _sum(field: str):
        vals = [s.get(field) for s in sessions]
        known = [v for v in vals if v is not None]
        if not known:
            return None, ("unknown" if sessions else "complete")
        return sum(known), ("complete" if len(known) == len(vals) else "partial")

    out_total, out_cov = _sum("output_tokens")
    rea_total, rea_cov = _sum("reasoning_tokens")
    in_total, in_cov = _sum("input_tokens")
    share = round(rea_total / out_total, 3) if (rea_total is not None and out_total) else None
    return {"sessions": sessions, "skipped_files": skipped,
            "input_tokens": in_total, "input_coverage": in_cov,
            "output_tokens": out_total, "output_coverage": out_cov,
            "reasoning_tokens": rea_total, "reasoning_coverage": rea_cov,
            "reasoning_share": share,
            "coverage": "complete" if in_cov == out_cov == "complete" else ("unknown" if in_cov == out_cov == "unknown" else "partial")}


def _num(value: Optional[int], coverage: str = "complete") -> str:
    if value is None:
        return "unknown"
    text = f"{value:,}"
    return text if coverage == "complete" else text + f" ({coverage} coverage)"


def format_report(rep: Dict[str, Any]) -> str:
    share = rep["reasoning_share"]
    share_txt = f"{share:.0%}" if share is not None else "unknown"
    lines = ["", "=== HookBrake reasoning-token report ===",
             f"  Sessions: {len(rep['sessions'])} (skipped {rep['skipped_files']} unreadable or unknown files)",
             f"  Output tokens: {_num(rep['output_tokens'], rep['output_coverage'])}, of which reasoning: "
             f"{_num(rep['reasoning_tokens'], rep['reasoning_coverage'])} ({share_txt})",
             f"  Input tokens: {_num(rep['input_tokens'], rep['input_coverage'])}"]
    for s in rep["sessions"][:20]:
        out = f"{s['output_tokens']:,}" if s.get("output_tokens") is not None else "unknown"
        rea = f"{s['reasoning_tokens']:,}" if s.get("reasoning_tokens") is not None else "unknown"
        share = f"{s['reasoning_share']:.0%}" if s.get("reasoning_share") is not None else "unknown"
        lines.append(f"    {s['agent']:<7} output {out:>9}  reasoning {rea:>9} ({share}, {s['reasoning_basis']})  "
                     f"effort: {s['effort']}  coverage: {s.get('coverage', 'unknown')}  {Path(s['file']).name}")
    lines.append("  Measure only. Whether a lower reasoning effort would give the same result is NOT tested here.")
    lines.append("")
    return "\n".join(lines)
