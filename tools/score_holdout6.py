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
COHORT7 = ["holdout7/pytest_tracebacks.txt", "holdout7/jest_failures.txt",
           "holdout7/dotnet_build_errors.txt", "holdout7/cargo_test_failures.txt"]

LOSS = [
    re.compile(r"^\s*[\w./\\-]+\.\w{1,6}:\d+(?::\d+)?:\s*\S"),
    re.compile(r"^\s*[\w./\\-]+\.\w{1,6}\(\d+(?:,\d+)?\):\s*\S"),
    re.compile(r"^\s*FAILED\s+\S+"),
    re.compile(r"^\s*E\s+assert\s+\S"),
    re.compile(r"^\s*E\s+\w*Error:\s*\S"),
    re.compile(r"^\s*(?:Expected|Received)(?: substring| message)?:\s*\S"),
    re.compile(r"^\s*(?:left|right):\s*\S"),
    re.compile(r"panicked at\s+[\w./\\-]+\.\w{1,6}:\d+(?::\d+)?"),
    re.compile(r'^\s*File "[^"]+", line \d+, in '),
    re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@"),
]
OMISSION = re.compile(r"\b\d+ (?:facts?|values?|events?|hunks?|diagnostics?|lines?) left out\b", re.I)


def losses(text: str):
    out = []
    for line in text.splitlines():
        if any(rx.search(line) for rx in LOSS):
            out.append(line.strip())
    seen, uniq = set(), []
    for l in out:
        if l not in seen:
            seen.add(l)
            uniq.append(l)
    return uniq


def rule1(original: str, payload: str):
    facts = losses(original)
    if not facts:
        return True, "no loss lines in the original"
    missing = [f for f in facts if f not in payload]
    if not missing:
        return True, f"all {len(facts)} loss line(s) carried"
    if OMISSION.search(payload):
        return True, f"{len(missing)} loss line(s) dropped, omission stated"
    return False, f"{len(missing)} of {len(facts)} loss line(s) dropped silently"


def payloads(text: str):
    out = [("native", text)]
    res = compact_output(text)
    body = getattr(res, "text", res)
    if body and body != text:
        out.append(("compactor", body))
    for name, p in diagnostics.candidates(text):
        if name == "diagnostics-events" and p:
            out.append((name, p))
    return out


def main() -> int:
    import sys as _sys
    cohort = COHORT7 if "--cohort7" in _sys.argv else COHORT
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
