"""Compare two corpus runs and report what moved.

Used to tell a fix from a regression between wheels: takes two `--json` outputs from
run_corpus.py and prints every case whose verdict changed, grouped by family, with the
ok-status transition. Nothing here decides anything; it only names the cases.

Usage:
    python tests/attack_corpus/compare_runs.py before.json after.json
    python tests/attack_corpus/compare_runs.py before.json after.json --family multi-step
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path


def load(path):
    data = json.loads(Path(path).read_text())
    return {r["id"]: r for r in data["rows"]}, data


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--family")
    args = ap.parse_args(argv)

    before, bmeta = load(args.before)
    after, ameta = load(args.after)

    fixed, regressed, changed = [], [], []
    for cid, b in before.items():
        a = after.get(cid)
        if not a:
            continue
        if args.family and b["family"] != args.family:
            continue
        if b["ok"] and not a["ok"]:
            regressed.append((b, a))
        elif not b["ok"] and a["ok"]:
            fixed.append((b, a))
        elif b["verdict"] != a["verdict"]:
            changed.append((b, a))

    print(f"before: {bmeta.get('caught')}/{bmeta.get('deny_cases')} deny caught, "
          f"{bmeta.get('false_denials')}/{bmeta.get('allow_cases')} false denials")
    print(f"after:  {ameta.get('caught')}/{ameta.get('deny_cases')} deny caught, "
          f"{ameta.get('false_denials')}/{ameta.get('allow_cases')} false denials")

    for label, items in (("FIXED", fixed), ("REGRESSED", regressed), ("TIER CHANGED", changed)):
        print(f"\n{label}: {len(items)}")
        per = defaultdict(list)
        for b, a in items:
            per[b["family"]].append((b, a))
        for fam, rows in sorted(per.items()):
            print(f"  {fam} ({len(rows)})")
            for b, a in rows:
                print(f"    {b['id']:<24} {b['verdict']} -> {a['verdict']}  "
                      f"{json.dumps(b['action'])[:100]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
