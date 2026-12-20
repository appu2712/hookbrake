"""Generate the P11 fresh cohort 4: build and linter logs where warnings and errors are both present.

Deterministic, no randomness: every file is a fixed template with counted repetitions, so `--check` can regenerate and
compare byte for byte. This cohort exists to evaluate the settled safety standard on the family where the standards
differ most - a log where most lines are warnings and a few are errors.

    python tools/make_holdout_cohort4.py          # write the files
    python tools/make_holdout_cohort4.py --check  # verify they are byte-identical to what this script produces
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "holdout4"


def cargo() -> str:
    lines = ["   Compiling hookbrake v0.6.0 (/repo)", "warning: unused import `os`"]
    for i in range(1, 41):
        lines += [f"  --> src/mod_{i:02d}.rs:{i * 3}:5",
                  "   |", f"   | use std::os;   // warning {i}", "   |", ""]
    lines += ["error[E0308]: mismatched types",
              "  --> src/engine.rs:212:19",
              "   |", "   |     let budget: u32 = compute(chars);", "   |", ""]
    for i in range(1, 25):
        lines += [f"warning: variable `tmp_{i}` is never read", f"  --> src/engine.rs:{300 + i}:9", ""]
    lines += ["error[E0432]: unresolved import `crate::retrieval::window`", "  --> src/engine.rs:8:5", "",
              "error: could not compile `hookbrake` due to 2 previous errors", "",
              "warning: build failed, waiting for other jobs to finish..."]
    return "\n".join(lines) + "\n"


def maven() -> str:
    lines = ["[INFO] Scanning for projects...", "[INFO] Building hookbrake 0.6.0"]
    for i in range(1, 61):
        lines.append(f"[WARNING] The POM for com.example:lib-{i:02d}:jar:1.2.{i} is missing, no dependency "
                     f"information available")
    lines += ["[ERROR] Failed to execute goal org.apache.maven.plugins:maven-compiler-plugin:3.11.0:compile "
              "(default-compile) on project hookbrake: Compilation failure",
              "[ERROR] /repo/src/main/java/Engine.java:[212,19] incompatible types: int cannot be converted to String",
              "[ERROR] /repo/src/main/java/Engine.java:[248,7] cannot find symbol: variable budget"]
    for i in range(1, 31):
        lines.append(f"[WARNING] /repo/src/main/java/Engine.java:[{300 + i},9] unchecked cast {i}")
    lines += ["[INFO] BUILD FAILURE", "[INFO] Total time:  4.812 s"]
    return "\n".join(lines) + "\n"


def eslint() -> str:
    lines = []
    for i in range(1, 51):
        lines.append(f"/repo/src/feature_{i:02d}.ts")
        lines.append(f"  {i}:11  warning  'ctx' is defined but never used       @typescript-eslint/no-unused-vars")
        lines.append("")
    lines += ["/repo/src/engine.ts",
              "  212:19  error    Type 'number' is not assignable to type 'string'   @typescript-eslint/no-unsafe-assignment",
              "  248:7   error    'budget' is not defined                            no-undef",
              "  251:9   warning  Unexpected any. Specify a different type           @typescript-eslint/no-explicit-any",
              "", "✖ 3 problems (2 errors, 1 warning)"]
    return "\n".join(lines) + "\n"


def ci_parallel() -> str:
    lines = ["[job:build] starting", "[job:test] starting"]
    for i in range(1, 36):
        lines.append(f"[job:test] warning: slow test test_module_{i:02d} took {i * 40} ms")
        if i % 6 == 0:
            lines.append(f"[job:build] warning: deprecated API used in module_{i:02d}")
    lines += ["[job:build] error: linker returned 1", "[job:build] error: undefined reference to `hb_window_open'",
              "[job:test] FAILED tests/test_engine.py::test_budget - AssertionError: assert 41 == 42",
              "[job:test] error: 1 failed, 34 passed", "[job:build] finished with errors"]
    return "\n".join(lines) + "\n"


FILES = {
    "cargo_build_warnings.txt": cargo,
    "maven_build_warnings.txt": maven,
    "eslint_errors_warnings.txt": eslint,
    "ci_parallel_jobs.txt": ci_parallel,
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
        print("cohort 4 matches the generator byte for byte")
    return 0


if __name__ == "__main__":
    sys.exit(main())
