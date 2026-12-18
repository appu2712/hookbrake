"""Cohort 6's rule-1 check, implementing the loss definition frozen in the preregistration.

Written after the preregistration and before the scoring run: the definition was fixed first, this is its code.

    python tools/score_holdout6.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake.compactor import compact_output  # noqa: E402
from hookbrake import diagnostics  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
COHORT = ["holdout6/pytest_tracebacks.txt", "holdout6/jest_failures.txt",
          "holdout6/dotnet_build_errors.txt", "holdout6/cargo_test_failures.txt"]
COHORT9 = ["holdout9/pytest_tracebacks.txt", "holdout9/jest_failures.txt",
           "holdout9/dotnet_build_errors.txt", "holdout9/cargo_test_failures.txt"]
COHORT8 = ["holdout8/pytest_tracebacks.txt", "holdout8/jest_failures.txt",
           "holdout8/dotnet_build_errors.txt", "holdout8/cargo_test_failures.txt"]
COHORT7 = ["holdout7/pytest_tracebacks.txt", "holdout7/jest_failures.txt",
           "holdout7/dotnet_build_errors.txt", "holdout7/cargo_test_failures.txt"]

#: Rule 1 used to keep its own list of what counts as a loss, beside the loss definition in `coverage`. The two
#: disagreed: this file reported 3 of 7 lines dropped on a payload the definition passed. The list is gone. The verdict
#: now comes from `coverage.extraction_coverage`, and the per-line listing below is produced by that module's own
#: detectors so the report cannot describe a different rule from the one that decided.
from hookbrake import coverage as _cov  # noqa: E402


def losses(text: str):
    """Every line the loss definition treats as carrying a fact, for the human reading the report."""
    out = []
    for line in text.splitlines():
        if _cov._PASSING_LINE.search(line):
            continue
        if (_cov._LOCATION.search(line) or _cov._TRACEBACK_FRAME.match(line) or _cov._PANIC_SITE.search(line)
                or _cov._FAILED_IDENTITY.match(line) or _cov._HUNK.match(line)
                or _cov._BUILD_DIAGNOSTIC.match(line) or _cov._PAREN_LOCATION.match(line)
                or _cov._EXPECTED_RECEIVED.match(line) or _cov._COMPARED_VALUE.match(line)):
            out.append(line.strip())
    seen, uniq = set(), []
    for line in out:
        if line not in seen:
            seen.add(line)
            uniq.append(line)
    return uniq


def rule1(original: str, payload: str):
    """Rule 1 as the preregistration states it, asked of the one implementation of that definition."""
    cov = _cov.extraction_coverage(original, payload)
    if cov.ok:
        return True, cov.reason
    return False, cov.reason


def payloads(text: str, artifacts_dir=None):
    import tempfile as _tempfile
    tmp = None
    if artifacts_dir is None:
        tmp = _tempfile.TemporaryDirectory()
        artifacts_dir = Path(tmp.name)
    out = [("native", text)]
    res = compact_output(text)
    body = getattr(res, "text", res)
    if body and body != text:
        out.append(("compactor", body))
    # The arms are built by the controller's own builder, so the checker measures the payload the controller would
    # actually offer. A raw index names no handle and is correctly refused; the routed one is the candidate.
    from hookbrake import controller as _ctl
    for arm in ("diagnostics-events", "diagnostics-indexed"):
        payload, _handle, _pres = _ctl._build(arm, text, artifacts_dir, 4000, False)
        if payload and payload != text:
            out.append((arm, payload))
    return out


def main() -> int:
    import sys as _sys
    cohort = (COHORT9 if "--cohort9" in _sys.argv else
              COHORT8 if "--cohort8" in _sys.argv else
              COHORT7 if "--cohort7" in _sys.argv else COHORT)
    report = {}
    for name in cohort:
        text = (FIXTURES / name).read_text(encoding="utf-8")
        rows = []
        for label, payload in payloads(text):
            ok, why = rule1(text, payload)
            rows.append({"payload": label, "chars": len(payload), "rule1": ok, "why": why})
        report[name] = {"native_chars": len(text), "loss_lines": len(losses(text)), "payloads": rows}
        print(f"\n{name}  native={len(text)} loss_lines={len(losses(text))}")
        for r in rows:
            mark = "PASS" if r["rule1"] else "FAIL"
            print(f"  {mark} {r['payload']:18} chars={r['chars']:>5}  {r['why']}")
    fails = [n for n, d in report.items() for p in d["payloads"] if not p["rule1"]]
    print(f"\nrule 1 (zero tolerance): {'FAILS' if fails else 'HOLDS'} across {len(cohort)} files")
    print(json.dumps({"rule1_holds": not fails, "report": report}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
