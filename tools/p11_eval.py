"""P11 controller evaluation, shadow mode only.

    python tools/p11_eval.py --split dev
    python tools/p11_eval.py --split holdout

The corpus split, the endpoint, the comparator and the noninferiority rule are fixed in
docs/audit/p11-preregistration.md, committed before this script was first run. Nothing here tunes anything: it reads
fixtures, asks the controller for a decision, and prints what happened.

Every number is local characters. There is no provider token count in this environment and this script does not
pretend to one.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import controller as ctl  # noqa: E402
from hookbrake.compactor import compact_output  # noqa: E402
from hookbrake import diagnostics, invariants  # noqa: E402
from hookbrake.retrieval import read as read_handle, search_dirs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"

DEV = ["noisy_pytest_1fail59pass.txt", "noisy_pytest_40fail.txt", "long_traceback.txt"]
HOLDOUT = ["build_gcc_errors.txt", "build_gcc_interleaved_canary.txt"]
#: The fresh cohort, preregistered in docs/audit/p11-holdout2-preregistration.md and run ONCE. Paths are relative to
#: tests/fixtures.
COHORT2 = ["holdout2/json_github_issues.json", "holdout2/json_npm_audit.json",
           "holdout2/table_ps_aux.txt", "holdout2/table_kubectl_pods.txt"]
#: Cohort 3: the machine-readable payloads that evaluate the JSON guard fix. Preregistered in
#: docs/audit/p11-holdout3-preregistration.md and run once per condition (shapes on, shapes off).
COHORT3 = ["holdout3/json_openapi_spec.json", "holdout3/json_ci_jobs.json", "holdout3/json_lockfile.json",
           "holdout3/ndjson_events.ndjson"]
#: Cohort 4: build and linter logs where most lines are warnings and a few are errors - the family where the safety
#: standards differ most. Preregistered in docs/audit/p11-holdout4-preregistration.md and run ONCE.
COHORT4 = ["holdout4/cargo_build_warnings.txt", "holdout4/maven_build_warnings.txt",
           "holdout4/eslint_errors_warnings.txt", "holdout4/ci_parallel_jobs.txt"]
#: Cohort 5: four families that appear in no earlier cohort, table or result - Go test, TypeScript, Docker build and
#: mypy. Preregistered in docs/audit/p11-holdout5-preregistration.md and run ONCE.
COHORT5 = ["holdout5/go_test_failures.txt", "holdout5/tsc_errors.txt",
           "holdout5/docker_build_error.txt", "holdout5/mypy_notes_errors.txt"]
#: Cohort 6: four families no cohort has scored - pytest tracebacks, Jest diffs, Roslyn parenthesised diagnostics and
#: cargo test panics. Preregistered in docs/audit/p11-holdout6-preregistration.md and run ONCE.
COHORT6 = ["holdout6/pytest_tracebacks.txt", "holdout6/jest_failures.txt",
           "holdout6/dotnet_build_errors.txt", "holdout6/cargo_test_failures.txt"]
#: Cohort 7: fresh files in cohort 6's four families, testing the merged verifier rather than the strategy.
#: Preregistered in docs/audit/p11-holdout7-preregistration.md and run ONCE.
COHORT7 = ["holdout7/pytest_tracebacks.txt", "holdout7/jest_failures.txt",
           "holdout7/dotnet_build_errors.txt", "holdout7/cargo_test_failures.txt"]
#: Cohort 8: fresh files in the same four families, run once under the per-place loss definition.
COHORT8 = ["holdout8/pytest_tracebacks.txt", "holdout8/jest_failures.txt",
           "holdout8/dotnet_build_errors.txt", "holdout8/cargo_test_failures.txt"]
#: Cohort 9: fresh files again, with the indexed candidate in the controller's strategy list and in the comparator arms.
COHORT9 = ["holdout9/pytest_tracebacks.txt", "holdout9/jest_failures.txt",
           "holdout9/dotnet_build_errors.txt", "holdout9/cargo_test_failures.txt"]
#: Cohort 10: fresh files, scored gross here and net by tools/net_cost.py --cohort 10.
COHORT10 = ["holdout10/pytest_tracebacks.txt", "holdout10/jest_failures.txt",
            "holdout10/dotnet_build_errors.txt", "holdout10/cargo_test_failures.txt"]
#: The comparator strategies, simplest first. `diagnostics-indexed` was excluded by the p11 preregistration on a
#: recorded measurement (2,746 characters against 1,399 for the event renderer on a 6,697-character log). Cohort 9 adds
#: it as an arm because the situation that measurement described has changed: on these four families the event renderer
#: is now refused by the loss definition, so the index is not competing with a render that is available. Its ratio is
#: still not comparable with a verbatim render's: the index is a pointer, and what it saves is what the model reads.
COMPARATORS = ["native", "compactor", "diagnostics-events", "diagnostics-indexed"]


def _simple(strategy: str, text: str, artifacts_dir: Path, standard: str = "declared-class",
            shapes: bool = False) -> Optional[Dict[str, Any]]:
    """One simple strategy's output on one fixture, verified by its own preservation class."""
    if strategy == "native":
        return {"payload": text, "verified": True, "route": "byte-exact", "note": "identical to the original"}
    if strategy == "compactor":
        res = compact_output(text, threshold_chars=4000, artifacts_dir=artifacts_dir, pointer_mode="handle",
                             shapes=shapes)
        if not res.was_compacted or res.final_chars >= res.original_chars:
            return None
        if res.preservation == "lexical-lossless":
            # A machine-readable payload whose values and lexemes are unchanged: nothing was left out, so there is no
            # artifact and the fact-level check does not apply. Verified by the lexical invariant, as the controller does.
            ok, note = invariants.verify("lexical-lossless", text, res.text)
            return {"payload": res.text, "verified": ok, "route": "lexical-lossless", "note": note}
        if res.handle:
            stored = read_handle(res.handle, search_dirs(artifacts_dir))
            ok = stored == text
            note = "stored original matches" if ok else "stored original missing or differs"
            facts_ok, facts_note = invariants.verify("diagnostic-facts", text, res.text)
            # The comparator goes through the same standard function the controller does, so it cannot keep the
            # characters the controller must spend on an omission statement. That asymmetry is what made cohort 4's
            # primary condition fail by 110 characters on one file.
            adjusted, reason, _stated = ctl.apply_safety_standard(
                res.text, facts_verified=facts_ok, note=facts_note, handle=res.handle, standard=standard)
            if adjusted is None:
                # Reported as a candidate that failed its standard, not dropped: a dropped candidate makes the check
                # look inert, and the harness has to show what the standard refused.
                return {"payload": res.text, "verified": False, "route": "artifact-recoverable",
                        "note": note + "; refused by the standard: " + reason}
            if not ok:
                return {"payload": res.text, "verified": False, "route": "artifact-recoverable", "note": note}
            return {"payload": adjusted, "verified": True, "route": "artifact-recoverable",
                    "note": note + "; " + reason}
        facts_ok, facts_note = invariants.verify("diagnostic-facts", text, res.text)
        adjusted, reason, _stated = ctl.apply_safety_standard(
            res.text, facts_verified=facts_ok, note=facts_note, handle=None, standard=standard)
        if adjusted is None:
            return {"payload": res.text, "verified": False, "route": "diagnostic-facts",
                    "note": "refused by the standard: " + reason}
        return {"payload": adjusted, "verified": True, "route": "diagnostic-facts", "note": reason}
    if strategy == "diagnostics-events":
        for name, payload in diagnostics.candidates(text):
            if name == "diagnostics-events":
                ok, note = invariants.verify("diagnostic-facts", text, payload)
                adjusted, reason, _stated = ctl.apply_safety_standard(
                    payload, facts_verified=ok, note=note, handle=None, standard=standard)
                if adjusted is None:
                    return {"payload": payload, "verified": False, "route": "diagnostic-facts",
                            "note": "refused by the standard: " + reason}
                return {"payload": adjusted, "verified": True, "route": "diagnostic-facts", "note": reason}
        return None
    return None


def evaluate(names: List[str], *, standard: str, shapes: bool = False) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        artifacts = Path(tmp)
        for name in names:
            text = (FIXTURES / name).read_text(encoding="utf-8")
            simple = {s: _simple(s, text, artifacts, standard, shapes) for s in COMPARATORS}
            decision = ctl.decide(text, artifacts_dir=artifacts, safety_standard=standard, shapes=shapes)
            rows.append({
                "fixture": name,
                "native_chars": len(text),
                "simple": {s: (None if v is None else {"chars": len(v["payload"]), "verified": v["verified"],
                                                       "route": v["route"], "note": v["note"]})
                           for s, v in simple.items()},
                "controller": {"action": decision.action, "strategy": decision.strategy,
                               "chars": decision.chosen_chars, "reasons": decision.reasons,
                               "emitted_equals_native": decision.emitted == text,
                               "overhead_chars": decision.overhead_chars,
                               "elapsed_ms": decision.elapsed_ms,
                               "rejected": decision.rejected},
            })
    return {"split": names, "standard": standard, "shapes": shapes, "rows": rows, "summary": summarise(rows)}


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The preregistered endpoint and comparator, plus the safety counts the gate needs."""
    totals = {s: 0 for s in COMPARATORS}
    unsafe_emissions = {s: 0 for s in COMPARATORS}
    for row in rows:
        for s in COMPARATORS:
            entry = row["simple"][s]
            if entry is None:
                totals[s] += row["native_chars"]        # a strategy that does not apply falls back to native
                continue
            if entry["verified"]:
                totals[s] += entry["chars"]
            else:
                totals[s] += row["native_chars"]        # an unverified output is not a candidate; fall back
                unsafe_emissions[s] += 1
    best_simple = min(totals, key=lambda s: (totals[s], COMPARATORS.index(s)))
    controller_total = sum(r["controller"]["chars"] for r in rows)
    per_fixture_ok = []
    for row in rows:
        best_here = min(
            ((row["simple"][s]["chars"], COMPARATORS.index(s)) for s in COMPARATORS
             if row["simple"][s] is not None and row["simple"][s]["verified"]),
            default=(row["native_chars"], 0),
        )
        per_fixture_ok.append({"fixture": row["fixture"], "controller": row["controller"]["chars"],
                               "best_simple": best_here[0], "noninferior": row["controller"]["chars"] <= best_here[0]})
    return {
        "totals": totals,
        "best_single_simple": best_simple,
        "best_single_simple_total": totals[best_simple],
        "controller_total": controller_total,
        "total_noninferior": controller_total <= totals[best_simple],
        "per_fixture": per_fixture_ok,
        "per_fixture_noninferior": all(p["noninferior"] for p in per_fixture_ok),
        "unsafe_emissions_by_simple": unsafe_emissions,
        "unsafe_controller": sum(1 for r in rows if r["controller"]["action"] == "choose"
                                 and any("unsafe" in str(rj.get("why", "")) for rj in r["controller"]["rejected"]
                                         if rj.get("strategy") == r["controller"]["strategy"])),
        "overhead_chars_total": sum(r["controller"]["overhead_chars"] for r in rows),
        "emitted_equals_native_everywhere": all(r["controller"]["emitted_equals_native"] for r in rows),
        "declines": sum(1 for r in rows if r["controller"]["action"] == "decline"),
    }


def gate(result: Dict[str, Any]) -> Dict[str, Any]:
    """The preregistered decision rule, clause by clause. No clause is inferred from another."""
    s = result["summary"]
    return {
        "1_dev_total_margin_0": s["total_noninferior"],
        "2_dev_per_fixture_margin_0": s["per_fixture_noninferior"],
        "3_no_unsafe_selection": s["unsafe_controller"] == 0,
        "4_zero_hidden_model_visible_overhead": s["overhead_chars_total"] == 0 and s["emitted_equals_native_everywhere"],
        "5_no_added_calls": True,   # by construction: controller.decide reads only the payload it was given
        "6_fallback_tested": None,  # filled from the test suite; see tests/test_p11_controller.py
        "7_holdout_holds": None,    # filled by the holdout run
    }


def render(result: Dict[str, Any]) -> str:
    s = result["summary"]
    lines = ["fixture                              native   native?  compactor  diag-events   controller"]
    for row in result["rows"]:
        def cell(name: str) -> str:
            e = row["simple"][name]
            if e is None:
                return "  n/a"
            return ("%6d" % e["chars"]) + ("" if e["verified"] else "!")
        c = row["controller"]
        lines.append("%-36s %6d   %5s  %9s  %11s   %5d %s" % (
            row["fixture"][:36], row["native_chars"], "-", cell("compactor"), cell("diagnostics-events"),
            c["chars"], c["strategy"] if c["action"] == "choose" else "DECLINE"))
    lines.append("")
    lines.append("  `!` marks a candidate that FAILED its own preservation verifier - not a legal emission")
    lines.append("")
    lines.append("totals (a strategy that does not apply, or fails verification, falls back to native):")
    for name in COMPARATORS:
        lines.append("  %-18s %8d chars   unsafe on %d fixture(s)" % (name, s["totals"][name],
                                                                     s["unsafe_emissions_by_simple"][name]))
    lines.append("  %-18s %8d chars" % ("controller", s["controller_total"]))
    lines.append("")
    lines.append("best single simple strategy: %s at %d chars" % (s["best_single_simple"],
                                                                 s["best_single_simple_total"]))
    lines.append("controller total: %d chars -> noninferior: %s" % (s["controller_total"], s["total_noninferior"]))
    for p in s["per_fixture"]:
        lines.append("  %-38s controller %6d  best simple %6d  %s" % (
            p["fixture"][:38], p["controller"], p["best_simple"], "ok" if p["noninferior"] else "WORSE"))
    lines.append("")
    lines.append("declines: %d of %d   overhead chars: %d   emitted == native everywhere: %s   unsafe selections: %d"
                 % (s["declines"], len(result["rows"]), s["overhead_chars_total"],
                    s["emitted_equals_native_everywhere"], s["unsafe_controller"]))
    lines.append("all numbers are local characters of the payload the model would see; not provider tokens")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "holdout", "both", "cohort2", "cohort3", "cohort4", "cohort5", "cohort6", "cohort7", "cohort8", "cohort9", "cohort10"], default="dev")
    ap.add_argument("--shapes", choices=["on", "off"], default="off",
                    help="pass the compact_shapes switch the way the wrapper does; cohort 3 runs both conditions")
    ap.add_argument("--standard", choices=list(ctl.SAFETY_STANDARDS), default=ctl.DEFAULT_SAFETY_STANDARD)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out: Dict[str, Any] = {}
    if args.split in ("dev", "both"):
        out["dev"] = evaluate(DEV, standard=args.standard)
    if args.split in ("holdout", "both"):
        out["holdout"] = evaluate(HOLDOUT, standard=args.standard)
    if args.split == "cohort2":
        out["cohort2"] = evaluate(COHORT2, standard=args.standard)
    if args.split == "cohort3":
        out["cohort3"] = evaluate(COHORT3, standard=args.standard, shapes=(args.shapes == "on"))
    if args.split == "cohort4":
        out["cohort4"] = evaluate(COHORT4, standard=args.standard)
    if args.split == "cohort5":
        out["cohort5"] = evaluate(COHORT5, standard=args.standard)
    if args.split == "cohort6":
        out["cohort6"] = evaluate(COHORT6, standard=args.standard)
    if args.split == "cohort7":
        out["cohort7"] = evaluate(COHORT7, standard=args.standard)
    if args.split == "cohort8":
        out["cohort8"] = evaluate(COHORT8, standard=args.standard)
    if args.split == "cohort9":
        out["cohort9"] = evaluate(COHORT9, standard=args.standard)
    if args.split == "cohort10":
        out["cohort10"] = evaluate(COHORT10, standard=args.standard)
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    for key, result in out.items():
        print("=" * 100)
        print("split: %s   standard: %s   shapes: %s" % (key, args.standard, args.shapes))
        print(render(result))
        print()
        for clause, value in gate(result).items():
            print("  gate %-38s %s" % (clause, value))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
