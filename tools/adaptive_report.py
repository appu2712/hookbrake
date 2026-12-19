"""Final figures for the authorised adaptive measurement, across the two ledgers it needed.

The first ledger stopped on a host restart with one attempt unreconciled; the continuation ran the remainder. This merges
them by (task, pair, arm) rather than by attempt number, because attempt numbers restart in a new ledger, and it keeps any
arm measured twice visible instead of silently picking one.

    python tools/adaptive_report.py --run2 ~/hb-adaptive/run2 --run3 ~/hb-adaptive/run3
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

TASKS = ("masked-second-defect", "measure-then-change", "misleading-upstream-log")


def load(run: Path) -> list:
    path = run / "progress.json"
    if not path.exists():
        return []
    return [row for row in json.loads(path.read_text(encoding="utf-8")) if row.get("arm") in ("native", "hookbrake")]


def merge(runs):
    cells = {}
    duplicates = []
    for run in runs:
        for row in load(run):
            key = (row["task"], row["pair"], row["arm"])
            tokens = (row.get("usage") or {}).get("total_tokens")
            if key in cells and cells[key]["tokens"] != tokens:
                duplicates.append({"task": row["task"], "pair": row["pair"], "arm": row["arm"],
                                   "kept": cells[key]["tokens"], "also_measured": tokens,
                                   "kept_status": cells[key]["status"], "also_status": row["status"]})
            cells[key] = {"tokens": tokens, "status": row.get("status"), "entry": row["entry"]}
    return cells, duplicates


def report(cells, duplicates) -> dict:
    out = {"per_task": {}, "pairs": 0, "excluded": [], "duplicates": duplicates, "detail": []}
    ratios = []
    for task in TASKS:
        pairs = sorted({pair for (t, pair, _arm) in cells if t == task})
        task_ratios = []
        for pair in pairs:
            native = cells.get((task, pair, "native"))
            hooked = cells.get((task, pair, "hookbrake"))
            if not native or not hooked:
                out["excluded"].append({"task": task, "pair": pair, "reason": "arm missing"})
                continue
            if native["status"] != "correct" or hooked["status"] != "correct":
                out["excluded"].append({"task": task, "pair": pair, "native": native["status"],
                                        "hookbrake": hooked["status"]})
                continue
            if not isinstance(native["tokens"], int) or not isinstance(hooked["tokens"], int) or native["tokens"] <= 0:
                out["excluded"].append({"task": task, "pair": pair, "reason": "usage unknown"})
                continue
            task_ratios.append(hooked["tokens"] / native["tokens"])
            out["detail"].append({"task": task, "pair": pair, "native": native["tokens"],
                                  "hookbrake": hooked["tokens"],
                                  "ratio": round(hooked["tokens"] / native["tokens"], 3)})
        ratios.extend(task_ratios)
        out["per_task"][task] = {
            "pairs": len(task_ratios),
            "ratios": [round(r, 3) for r in task_ratios],
            "median": round(statistics.median(task_ratios), 3) if task_ratios else None,
            "range": [round(min(task_ratios), 3), round(max(task_ratios), 3)] if task_ratios else None,
        }
    out["pairs"] = len(ratios)
    if ratios:
        out["pooled_median"] = round(statistics.median(ratios), 3)
        out["pooled_range"] = [round(min(ratios), 3), round(max(ratios), 3)]
        out["sign_test"] = {"wins": sum(1 for r in ratios if r < 1.0), "of": len(ratios)}
    out["note"] = ("Descriptive only. Eight pairs over three tasks is not an estimate of a general effect; the per-task "
                   "ranges are wide enough that only the direction is worth reading, and T3 has two pairs. Nothing here "
                   "is confirmatory.")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run2", required=True)
    parser.add_argument("--run3", required=True)
    args = parser.parse_args(argv)
    cells, duplicates = merge([Path(args.run2), Path(args.run3)])
    out = report(cells, duplicates)
    Path(args.run3, "final.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
