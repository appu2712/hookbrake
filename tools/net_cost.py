"""Net costing: the payload plus the retrieval it makes necessary, against the native original.

A gross figure charges only what the model reads first. This charges what it must fetch to answer, which is the number
that decides whether a candidate is a saving. Three cases per file:

    A  the model answers from the payload alone
    B  the model retrieves once (the event the payload names)
    C  the model retrieves the whole original

Usage:
    python tools/net_cost.py --cohort 10
    python tools/net_cost.py --files holdout9/pytest_tracebacks.txt holdout9/jest_failures.txt
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import artifacts, controller as ctl, retrieval  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"

COHORTS = {
    9: ["holdout9/pytest_tracebacks.txt", "holdout9/jest_failures.txt",
        "holdout9/dotnet_build_errors.txt", "holdout9/cargo_test_failures.txt"],
    10: ["holdout10/pytest_tracebacks.txt", "holdout10/jest_failures.txt",
         "holdout10/dotnet_build_errors.txt", "holdout10/cargo_test_failures.txt"],
}


def cost_one(name: str, standard: str = "declared-class-with-count") -> dict:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    native = len(text)
    with tempfile.TemporaryDirectory() as d:
        store = Path(d)
        out = ctl.decide(text, artifacts_dir=store, safety_standard=standard)
        row = next((c for c in out.candidates if c["strategy"] == out.strategy), {})
        handle = row.get("handle")
        payload = len(out.payload)
        whole = len(retrieval.read(handle, [store]) or "") if handle else 0
        one = 0
        if handle:
            rows = artifacts.events_of(store, handle)
            if rows:
                try:
                    one = len(artifacts.retrieve(store, handle, mode="event",
                                                 event_id=rows[0]["identity"], context=3))
                except Exception:  # noqa: BLE001 - no bounded route
                    one = whole
    return {"fixture": name, "native": native, "action": out.action, "strategy": out.strategy,
            "payload": payload, "one": one, "whole": whole,
            "net_a": native - payload, "net_b": native - (payload + one), "net_c": native - (payload + whole),
            "bounded": bool(one) and one < whole}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cohort", type=int, choices=sorted(COHORTS))
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--standard", default="declared-class-with-count")
    args = ap.parse_args()
    names = args.files or (COHORTS[args.cohort] if args.cohort else [])
    if not names:
        ap.error("give --cohort N or --files ...")

    rows = [cost_one(n, args.standard) for n in names]
    print("%-34s %7s %7s %6s %6s %6s %9s %9s %9s" %
          ("fixture", "native", "payload", "one", "whole", "net A", "net B", "net C", "route"))
    for r in rows:
        print("%-34s %7d %7d %6d %6d %+9d %+9d %+9d  %s" %
              (r["fixture"], r["native"], r["payload"], r["one"], r["whole"],
               r["net_a"], r["net_b"], r["net_c"],
               ("bounded" if r["bounded"] else "whole-file") if r["action"] == "choose" else "declined"))
    chosen = [r for r in rows if r["action"] == "choose"]
    if chosen:
        print("\nchosen only: native %d | net A %+d | net B %+d | net C %+d"
              % (sum(r["native"] for r in chosen), sum(r["net_a"] for r in chosen),
                 sum(r["net_b"] for r in chosen), sum(r["net_c"] for r in chosen)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
