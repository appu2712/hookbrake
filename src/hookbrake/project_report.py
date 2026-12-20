"""`hookbrake report --by project`: token use per project, from local session logs only.

Nothing is sent anywhere. A project is the working directory recorded in the log (its folder name, or the
full path with --full-path). Cost is NOT guessed: prices change, so dollars appear only if you pass your
own per-million-token prices.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import reasoning


def project_identity(cwd: str) -> str:
    """Canonical identity for one workspace: absolute, symlinks resolved, case-folded on Windows.

    Two checkouts called `proj` in different parents are different projects, and the same checkout reached by two
    paths is one project (audit finding A7). The folder name is only a display label.
    """
    if not cwd:
        return ""
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(os.path.expanduser(cwd))))
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(cwd))


def _sum_known(values: List[Optional[int]]):
    known = [v for v in values if v is not None]
    if not known:
        return None, ("unknown" if values else "complete")
    return sum(known), ("complete" if len(known) == len(values) else "partial")


def build(paths: List[Path], full_path: bool = False, price_in: Optional[float] = None,
          price_cached: Optional[float] = None, price_out: Optional[float] = None) -> Dict[str, Any]:
    scan = reasoning.scan(paths)
    projects: Dict[str, Dict[str, Any]] = {}
    for s in scan["sessions"]:
        cwd = s.get("cwd") or ""
        ident = project_identity(cwd) or "(unknown)"
        name = "(unknown)" if not cwd else (cwd if full_path else (Path(cwd).name or cwd))
        p = projects.setdefault(ident, {"project": name, "path": ident, "sessions": 0, "_in": [], "_cached": [],
                                        "_out": [], "_rea": [], "agents": set()})
        p["sessions"] += 1
        p["_in"].append(s.get("input_tokens"))
        p["_cached"].append(s.get("cached_input_tokens"))
        p["_out"].append(s.get("output_tokens"))
        p["_rea"].append(s.get("reasoning_tokens"))
        p["agents"].add(s["agent"])
    priced = price_in is not None and price_out is not None
    rows = []
    for p in projects.values():
        p["agents"] = sorted(p["agents"])
        p["input_tokens"], in_cov = _sum_known(p.pop("_in"))
        p["cached_input_tokens"], _ = _sum_known(p.pop("_cached"))
        p["output_tokens"], out_cov = _sum_known(p.pop("_out"))
        p["reasoning_tokens"], _ = _sum_known(p.pop("_rea"))
        p["coverage"] = "complete" if in_cov == out_cov == "complete" else (
            "unknown" if in_cov == out_cov == "unknown" else "partial")
        if priced:
            # A dollar figure over incomplete coverage is not a smaller number, it is a wrong one.
            if p["coverage"] != "complete" or p["input_tokens"] is None or p["cached_input_tokens"] is None \
                    or p["output_tokens"] is None:
                p["cost_coverage"] = "partial: prices not applied because usage is incomplete"
            else:
                fresh = max(0, p["input_tokens"] - p["cached_input_tokens"])
                p["cost"] = round((fresh * price_in + p["cached_input_tokens"] * (price_cached if price_cached is not None else price_in)
                                   + p["output_tokens"] * price_out) / 1e6, 4)
        rows.append(p)
    # Unknown usage sorts last rather than counting as zero.
    rows.sort(key=lambda r: (r["output_tokens"] or 0) + (r["input_tokens"] or 0), reverse=True)
    return {"projects": rows, "sessions": len(scan["sessions"]), "skipped_files": scan["skipped_files"], "priced": priced,
            "coverage": scan.get("coverage", "unknown"),
            "note": "Usage the log does not report stays unknown (never zero). Dollar cost only if you supply "
                    "prices, and only for projects whose usage is complete; Claude reasoning is an estimate."}


def format_report(rep: Dict[str, Any]) -> str:
    lines = ["", "=== HookBrake report by project ===", f"  Sessions: {rep['sessions']} (skipped {rep['skipped_files']})"]
    for p in rep["projects"][:30]:
        cost = f"  cost {p['cost']}" if "cost" in p else (f"  cost {p['cost_coverage']}" if "cost_coverage" in p else "")
        def _fmt(v):
            return f"{v:,}" if isinstance(v, int) else "unknown"
        lines.append(f"  {p['project']:<28} sessions {p['sessions']:>3}  input {_fmt(p['input_tokens']):>10}  "
                     f"output {_fmt(p['output_tokens']):>9}  reasoning {_fmt(p['reasoning_tokens']):>9}{cost}")
    lines.append("  " + rep["note"])
    lines.append("")
    return "\n".join(lines)
