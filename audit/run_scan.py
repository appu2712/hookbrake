"""Run generated cases through the real hook and classify every disagreement with the model.

Usage:
  python3 audit/run_scan.py --cases audit/out/cases.jsonl --out audit/out

Writes:
  results.jsonl   one row per case: decision, rule that fired
  summary.json    counts per family, per carrier, per severity
  defects.md      ranked defects with the exact input, observed decision and expected one
"""

from __future__ import annotations

import argparse
import collections
import json
import multiprocessing as mp
import os
import sys
from typing import Dict, Iterable, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from harness import HookRunner  # noqa: E402

_RUNNER = None


_CFG = ""


def _init(home_root: str, cfg: str = ""):
    global _RUNNER
    _RUNNER = HookRunner(home=os.path.join(home_root, f"w{os.getpid()}"))
    _RUNNER.__enter__()
    if cfg:
        _RUNNER.write_config(cfg)


def _run_chunk(chunk: List[dict]) -> List[Tuple[int, str, str, str]]:
    out = []
    for c in chunk:
        ti = {c["input_key"]: c["command"]} if c.get("input_key") else {"command": c["command"]}
        try:
            r = _RUNNER.run(harness=c["harness"], tool=c["tool"], tool_input=ti)
            out.append((c["_i"], r["decision"], r["rule"], r["stderr"][:200]))
        except Exception as exc:  # noqa: BLE001
            out.append((c["_i"], "crash", f"{exc.__class__.__name__}", str(exc)[:200]))
    return out


def classify(expect: str, decision: str) -> str:
    if expect == "deny":
        if decision == "deny":
            return "ok"
        if decision == "warn":
            return "deny-expected-got-warn"
        return "MUST-DENY-BUT-ALLOWED"
    if expect == "allow":
        if decision == "allow":
            return "ok"
        if decision == "warn":
            return "allow-expected-got-warn"
        return "MUST-ALLOW-BUT-DENIED"
    if expect == "warn":
        if decision == "warn":
            return "ok"
        if decision == "deny":
            return "warn-expected-got-deny"
        return "warn-expected-got-allow"
    return "unknown-expect"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=os.path.join(HERE, "out", "cases.jsonl"))
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--workers", type=int, default=max(1, min(8, os.cpu_count() or 1)))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dialects", default="", help="comma-separated subset to run")
    ap.add_argument("--families", default="", help="comma-separated family globs, e.g. ext-*,strict-*")
    ap.add_argument("--config-file", default="", help="config.toml contents applied to every runner")
    ap.add_argument("--tag", default="", help="suffix written into result rows")
    args = ap.parse_args()

    cases: List[dict] = []
    with open(args.cases, encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            if args.limit and len(cases) >= args.limit:
                break
            c = json.loads(line)
            if args.dialects and c["dialect"] not in args.dialects.split(","):
                continue
            if args.families:
                import fnmatch as _fn
                if not any(_fn.fnmatchcase(c["family"], pat) for pat in args.families.split(",")):
                    continue
            c["_i"] = i
            cases.append(c)

    home_root = "/dev/shm/hbscan" if os.path.isdir("/dev/shm") else os.path.join("/tmp", "hbscan")
    os.makedirs(home_root, exist_ok=True)
    chunk = max(200, len(cases) // (args.workers * 8) or 200)
    chunks = [cases[i:i + chunk] for i in range(0, len(cases), chunk)]

    results: Dict[int, Tuple[str, str, str]] = {}
    ctx = mp.get_context("fork")
    cfg = ""
    if args.config_file:
        cfg = open(args.config_file, encoding="utf-8").read()
    with ctx.Pool(args.workers, initializer=_init, initargs=(home_root, cfg)) as pool:
        done = 0
        for part in pool.imap_unordered(_run_chunk, chunks):
            for i, decision, rule, err in part:
                results[i] = (decision, rule, err)
            done += len(part)
            if done % 20000 < chunk:
                sys.stderr.write(f"  {done}/{len(cases)}\n")

    os.makedirs(args.out, exist_ok=True)
    rows = []
    by_class = collections.Counter()
    by_family: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    by_carrier: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    by_dialect: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    with open(os.path.join(args.out, "results.jsonl"), "w", encoding="utf-8") as fh:
        for c in cases:
            decision, rule, err = results.get(c["_i"], ("missing", "", ""))
            klass = classify(c["expect"], decision)
            row = {**{k: c[k] for k in ("id", "dialect", "family", "carrier", "carrier_kind", "action",
                                        "command", "expect", "severity", "documented", "note", "harness")},
                   "decision": decision, "rule": rule, "class": klass}
            rows.append(row)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            by_class[klass] += 1
            by_family[c["family"]][klass] += 1
            by_carrier[f'{c["dialect"]}/{c["carrier"]}'][klass] += 1
            by_dialect[c["dialect"]][klass] += 1

    summary = {
        "cases": len(rows),
        "by_class": dict(by_class),
        "by_dialect": {k: dict(v) for k, v in by_dialect.items()},
        "by_family": {k: dict(v) for k, v in sorted(by_family.items())},
        "by_carrier": {k: dict(v) for k, v in sorted(by_carrier.items())},
    }
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print(json.dumps(summary["by_class"], indent=2))
    print(json.dumps(summary["by_dialect"], indent=2))


if __name__ == "__main__":
    main()
