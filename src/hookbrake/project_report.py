"""`hookbrake report --by project`: token use per project, from local session logs only.

Nothing is sent anywhere. A project is the working directory recorded in the log (its folder name, or the
full path with --full-path). Cost is NOT guessed: prices change, so dollars appear only if you pass your
own per-million-token prices.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from . import reasoning


def build(paths: List[Path], full_path: bool = False, price_in: Optional[float] = None,
          price_cached: Optional[float] = None, price_out: Optional[float] = None) -> Dict[str, Any]:
    scan = reasoning.scan(paths)
    projects: Dict[str, Dict[str, Any]] = {}
    for s in scan["sessions"]:
        cwd = s.get("cwd") or ""
        name = "(unknown)" if not cwd else (cwd if full_path else (Path(cwd).name or cwd))
        p = projects.setdefault(name, {"project": name, "sessions": 0, "input_tokens": 0, "cached_input_tokens": 0,
                                       "output_tokens": 0, "reasoning_tokens": 0, "agents": set()})
        p["sessions"] += 1
        for k in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens"):
            p[k] += s[k]
        p["agents"].add(s["agent"])
    priced = price_in is not None and price_out is not None
    rows = []
    for p in projects.values():
        p["agents"] = sorted(p["agents"])
        if priced:
            fresh = max(0, p["input_tokens"] - p["cached_input_tokens"])
            p["cost"] = round((fresh * price_in + p["cached_input_tokens"] * (price_cached if price_cached is not None else price_in)
                               + p["output_tokens"] * price_out) / 1e6, 4)
        rows.append(p)
    rows.sort(key=lambda r: r["output_tokens"] + r["input_tokens"], reverse=True)
    return {"projects": rows, "sessions": len(scan["sessions"]), "skipped_files": scan["skipped_files"], "priced": priced,
            "note": "Claude logs here give output tokens only (input is 0). Dollar cost only if you supply prices; "
                    "Claude reasoning is an estimate."}


def format_report(rep: Dict[str, Any]) -> str:
    lines = ["", "=== HookBrake report by project ===", f"  Sessions: {rep['sessions']} (skipped {rep['skipped_files']})"]
    for p in rep["projects"][:30]:
        cost = f"  cost {p['cost']}" if "cost" in p else ""
        lines.append(f"  {p['project']:<28} sessions {p['sessions']:>3}  input {p['input_tokens']:>10,}  output {p['output_tokens']:>9,}  reasoning {p['reasoning_tokens']:>9,}{cost}")
    lines.append("  " + rep["note"])
    lines.append("")
    return "\n".join(lines)
