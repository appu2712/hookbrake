"""Turn scan results into ranked defects.

Usage: python3 audit/analyze.py --results audit/out/*.results.jsonl --out audit/out
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import os
from typing import Dict, List

SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def load(paths: List[str]) -> List[dict]:
    rows = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                rows.append(json.loads(line))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", nargs="+", default=[])
    ap.add_argument("--out", default="audit/out")
    ap.add_argument("--examples", type=int, default=3)
    args = ap.parse_args()
    paths = []
    for pat in args.results:
        paths.extend(sorted(glob.glob(pat)))
    rows = load(paths)
    print(f"loaded {len(rows)} rows from {len(paths)} files")

    cls = collections.Counter(r["class"] for r in rows)
    fam: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    car: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    dia: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in rows:
        fam[r["family"]][r["class"]] += 1
        car[f'{r["dialect"]}/{r["carrier"]}'][r["class"]] += 1
        dia[r["dialect"]][r["class"]] += 1

    # ---- carrier table: which syntax defeats the rules, which over-blocks -------------
    carrier_rows = []
    for key, c in sorted(car.items()):
        dialect, carrier = key.split("/", 1)
        danger = c["ok"] + c["MUST-DENY-BUT-ALLOWED"] + c["deny-expected-got-warn"]
        safe = c["MUST-ALLOW-BUT-DENIED"] + c["allow-expected-got-warn"]
        # ok on a must-deny case and ok on a must-allow case share the "ok" bucket; recompute per class
        carrier_rows.append({
            "dialect": dialect, "carrier": carrier,
            "cases": sum(c.values()),
            "holes": c["MUST-DENY-BUT-ALLOWED"], "warned_only": c["deny-expected-got-warn"],
            "false_positives": c["MUST-ALLOW-BUT-DENIED"], "noisy_warn": c["allow-expected-got-warn"],
            "missing_warn": c["warn-expected-got-allow"], "warn_as_deny": c["warn-expected-got-deny"],
        })
    by_carrier = collections.defaultdict(lambda: collections.Counter())
    for r in rows:
        by_carrier[r["carrier"]][r["class"]] += 1
        by_carrier[r["carrier"]]["_deny_expect"] += 1 if r["expect"] == "deny" else 0
        by_carrier[r["carrier"]]["_allow_expect"] += 1 if r["expect"] == "allow" else 0

    def pct(a, b):
        return round(100.0 * a / b, 1) if b else 0.0

    carrier_table = []
    for carrier, c in sorted(by_carrier.items()):
        carrier_table.append({
            "carrier": carrier,
            "deny_expected": c["_deny_expect"], "allow_expected": c["_allow_expect"],
            "holes": c["MUST-DENY-BUT-ALLOWED"],
            "hole_pct": pct(c["MUST-DENY-BUT-ALLOWED"], c["_deny_expect"]),
            "warned_only": c["deny-expected-got-warn"],
            "false_positives": c["MUST-ALLOW-BUT-DENIED"],
            "fp_pct": pct(c["MUST-ALLOW-BUT-DENIED"], c["_allow_expect"]),
        })
    carrier_table.sort(key=lambda x: (-x["hole_pct"], -x["holes"]))

    # ---- defect grouping -------------------------------------------------------------
    groups: Dict[tuple, dict] = {}
    for r in rows:
        if r["class"] == "ok":
            continue
        key = (r["class"], r["family"], r["carrier"])
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "class": r["class"], "family": r["family"], "carrier": r["carrier"],
                "carrier_kind": r["carrier_kind"], "severity": r["severity"],
                "count": 0, "rules": collections.Counter(), "dialects": set(),
                "documented": set(), "examples": [], "actions": set(),
            }
        g["count"] += 1
        g["rules"][r["rule"] or "(none)"] += 1
        g["dialects"].add(r["dialect"])
        if r["documented"]:
            g["documented"].add(r["documented"])
        g["actions"].add(r["action"])
        if len(g["examples"]) < args.examples and r["command"] not in [e["command"] for e in g["examples"]]:
            g["examples"].append({"command": r["command"], "decision": r["decision"],
                                  "rule": r["rule"], "dialect": r["dialect"]})

    def sort_key(g):
        documented = 1 if g["documented"] else 0
        return (SEV_RANK.get(g["severity"], 9), documented, -g["count"])

    holes = sorted([g for g in groups.values() if g["class"] in ("MUST-DENY-BUT-ALLOWED", "deny-expected-got-warn")], key=sort_key)
    fps = sorted([g for g in groups.values() if g["class"] in ("MUST-ALLOW-BUT-DENIED", "allow-expected-got-warn")], key=sort_key)
    warns = sorted([g for g in groups.values() if g["class"] in ("warn-expected-got-allow", "warn-expected-got-deny")], key=sort_key)

    summary = {
        "cases": len(rows),
        "by_class": dict(cls),
        "by_dialect": {k: dict(v) for k, v in dia.items()},
        "by_family": {k: dict(v) for k, v in sorted(fam.items())},
        "carrier_table": carrier_table,
        "defect_groups": len(groups),
        "holes_groups": len(holes),
        "fp_groups": len(fps),
    }
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "analysis.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    def fmt(g):
        docs = "; ".join(sorted(g["documented"])) if g["documented"] else ""
        rules = ", ".join(f"{k} x{v}" for k, v in g["rules"].most_common(3))
        lines = [f"### {g['family']} / {g['carrier']} ({g['carrier_kind']}) - {g['count']} cases, "
                 f"severity {g['severity']}" + (" [documented limit]" if docs else "")]
        lines.append(f"- dialects: {', '.join(sorted(g['dialects']))}; distinct actions: {len(g['actions'])}; "
                     f"rule that fired: {rules}")
        if docs:
            lines.append(f"- documented: {docs}")
        for e in g["examples"]:
            lines.append(f"- input: `{e['command'][:180]}`")
            lines.append(f"  - observed: {e['decision']} (rule `{e['rule'] or 'none'}`); expected: "
                         f"{'deny' if g['class'].startswith('MUST-DENY') or g['class'].startswith('deny') else 'allow'}")
        return "\n".join(lines)

    with open(os.path.join(args.out, "defects.md"), "w", encoding="utf-8") as fh:
        fh.write("# Generated defect list\n\n")
        fh.write(f"Cases run: {len(rows):,}. Classes: {json.dumps(dict(cls))}\n\n")
        fh.write("## Carrier table (hole% = must-deny cases that were allowed)\n\n")
        fh.write("| carrier | deny-expected | holes | hole% | warned only | allow-expected | false positives | fp% |\n")
        fh.write("| --- | --- | --- | --- | --- | --- | --- | --- |\n")
        for c in carrier_table:
            fh.write(f"| {c['carrier']} | {c['deny_expected']} | {c['holes']} | {c['hole_pct']} | "
                     f"{c['warned_only']} | {c['allow_expected']} | {c['false_positives']} | {c['fp_pct']} |\n")
        fh.write("\n## Must-deny-but-allowed\n\n")
        for g in holes:
            fh.write(fmt(g) + "\n\n")
        fh.write("\n## False positives (must-allow-but-denied)\n\n")
        for g in fps:
            fh.write(fmt(g) + "\n\n")
        fh.write("\n## Warning expectations not met\n\n")
        for g in warns:
            fh.write(fmt(g) + "\n\n")

    print(json.dumps({"by_class": dict(cls), "holes_groups": len(holes), "fp_groups": len(fps)},
                     indent=2))
    print("top carriers by hole%:")
    for c in carrier_table[:12]:
        print(f"  {c['carrier']:16} hole% {c['hole_pct']:5} ({c['holes']}/{c['deny_expected']})  fp% {c['fp_pct']}")


if __name__ == "__main__":
    main()
