"""Generate the P11 fresh cohort 5: four families that have never appeared in any earlier cohort or table.

Deterministic: fixed templates with counted repetitions, so `--check` regenerates and compares byte for byte. The point
of the family choice is novelty - Go test output, a TypeScript compiler log, a Docker build, and a mypy type-checker
log. None of those appears in cohorts 2, 3 or 4, in the dev or holdout sets, or in any earlier results table.

    python tools/make_holdout_cohort5.py          # write the files
    python tools/make_holdout_cohort5.py --check  # verify byte-identical regeneration
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "holdout5"


def go_test() -> str:
    lines = ["=== RUN   TestBuild", "--- PASS: TestBuild (0.02s)"]
    for i in range(1, 46):
        lines.append(f"# example.com/hb/pkg{i:02d}")
        lines.append(f"./pkg{i:02d}/util.go:{i * 7}:2: unused variable x{i}")
    lines += ["--- FAIL: TestWindow (0.11s)",
              "    window_test.go:42: got 41, want 42",
              "=== RUN   TestBudget", "--- FAIL: TestBudget (0.03s)",
              "    budget_test.go:12: budget 3 exceeded: got 4",
              "FAIL\tgithub.com/appu2712/hookbrake/internal/window\t0.14s",
              "FAIL"]
    return "\n".join(lines) + "\n"


def tsc() -> str:
    lines = []
    for i in range(1, 41):
        lines.append(f"src/module_{i:02d}.ts({i}:7): error TS6133: 'ctx' is declared but its value is never read.")
        lines.append(f"src/module_{i:02d}.ts({i + 1}:11): note: see declaration {i} for the parameter type")
    lines += ["src/engine.ts(212,19): error TS2322: Type 'number' is not assignable to type 'string'.",
              "src/engine.ts(248,7): error TS2304: Cannot find name 'budget'.",
              "src/engine.ts(251,9): error TS7006: Parameter 'row' implicitly has an 'any' type.",
              "Found 43 errors in 41 files.", "Errors  Files",
              "     2  src/engine.ts"]
    return "\n".join(lines) + "\n"


def docker_build() -> str:
    lines = ["[+] Building 41.2s (18/24)", " => [internal] load build definition from Dockerfile"]
    for i in range(1, 61):
        lines.append(f" => CACHED [stage-{i % 4} {i}/{60}] RUN apt-get install -y lib-{i:02d}")
    lines += [" => ERROR [build 7/9] RUN python -m compileall src",
              "------", " > [build 7/9] RUN python -m compileall src:",
              "0.412   File \"/src/engine.py\", line 212", "0.412     budget: int = compute(chars)",
              "0.412 SyntaxError: invalid syntax",
              "------", "ERROR: failed to solve: process \"/bin/sh -c python -m compileall src\" did not complete "
              "successfully: exit code: 1"]
    return "\n".join(lines) + "\n"


def mypy() -> str:
    lines = []
    for i in range(1, 36):
        lines.append(f"src/mod_{i:02d}.py:{i * 5}: note: Revealed type is \"builtins.int\"")
        lines.append(f"src/mod_{i:02d}.py:{i * 5 + 1}: error: Incompatible return value type (got \"int\", "
                     f"expected \"str\")  [return-value]")
    lines += ["src/engine.py:212: error: Incompatible types in assignment (expression has type \"int\", variable has "
              "type \"str\")  [assignment]",
              "src/engine.py:248: error: Name \"budget\" is not defined  [name-defined]",
              "src/engine.py:251: note: By default the bodies of untyped functions are not checked",
              "Found 37 errors in 36 files (checked 41 source files)"]
    return "\n".join(lines) + "\n"


FILES = {
    "go_test_failures.txt": go_test,
    "tsc_errors.txt": tsc,
    "docker_build_error.txt": docker_build,
    "mypy_notes_errors.txt": mypy,
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify the files match what this script produces")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    problems = []
    for name, fn in FILES.items():
        body = fn()
        path = OUT / name
        if args.check:
            try:
                current = path.read_text(encoding="utf-8")
            except OSError:
                problems.append(f"{name}: missing")
                continue
            if current != body:
                problems.append(f"{name}: differs from the generator ({len(current)} vs {len(body)} chars)")
        else:
            path.write_text(body, encoding="utf-8")
            print(f"{name}: {len(body):,} chars")
    if problems:
        for problem in problems:
            print("MISMATCH:", problem)
        return 1
    if args.check:
        print("cohort 5 matches the generator byte for byte")
    return 0


if __name__ == "__main__":
    sys.exit(main())
