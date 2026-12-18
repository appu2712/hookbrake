"""Generate cohort 10's fixtures deterministically, and verify them byte for byte.

Cohort 6 is preregistered in docs/audit/p11-holdout10-preregistration.md before any file here is scored. The generator
exists so the cohort can be rebuilt and checked rather than trusted: `--check` regenerates every file in memory and
compares it to what is on disk, and exits non-zero on any difference.

Four families, none of which has been scored in any earlier cohort: a Python traceback from failing tests, a Jest
failure with an expected/received diff, a Roslyn/MSVC parenthesised compiler diagnostic, and a cargo test panic.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "holdout10"


def pytest_tracebacks() -> str:
    lines = ["============================= test session starts ==============================",
             "platform linux -- Python 3.10.12, pytest-9.2.0", "rootdir: /work/svc", "collected 24 items", ""]
    for i in range(1, 19):
        lines.append(f"tests/test_mod{i:02d}.py::test_ok_{i} PASSED")
    lines += ["", "=================================== FAILURES ===================================",
              "_______________________________ test_parse_window ________________________________", "",
              "    def test_parse_window():", "        payload = load('window.json')",
              ">       assert parse(payload)['width'] == 42", "E       assert 79 == 80", "",
              "tests/test_window.py:33: AssertionError",
              "----------------------------- Captured stdout call -----------------------------",
              "loaded window.json with 11 keys", "",
              "_______________________________ test_divide_zero ________________________________", "",
              "    def test_divide_zero():", "        try:", "            divide(1, 0)",
              "        except ZeroDivisionError as exc:", ">           raise ValueError('bad input') from exc",
              "E           ValueError: bad input", "",
              "tests/test_calc.py:51: ValueError",
              "----------------------------- Captured stderr call -----------------------------",
              "Traceback (most recent call last):",
              '  File "/work/svc/app/calc.py", line 12, in divide',
              "    return a / b",
              "ZeroDivisionError: division by zero", "",
              "=========================== short test summary info ============================",
              "FAILED tests/test_window.py::test_parse_window - assert 79 == 80",
              "FAILED tests/test_calc.py::test_divide_zero - ValueError: bad input",
              "========================= 2 failed, 21 passed in 0.84s =========================", ""]
    return "\n".join(lines)


def jest_failures() -> str:
    lines = ["PASS src/util/total.test.ts", "PASS src/util/round.test.ts"]
    for i in range(1, 13):
        lines.append(f"PASS src/legacy/old{i:02d}.test.ts")
    lines += ["FAIL src/window/width.test.ts", "  ● width › rounds up to the next even value", "",
              "    expect(received).toBe(expected)", "",
              "    Expected: 80", "    Received: 79", "",
              "      16 |   const width = nextEven(41);", "      17 |",
              "    > 18 |   expect(width).toBe(62);", "         |                 ^",
              "      19 | });", "",
              "      at Object.<anonymous> (src/window/width.test.ts:22:9)", "",
              "  ● width › rejects a negative width", "",
              "    expect(received).toThrow(expected)", "",
              "    Expected substring: \"width must be positive\"",
              "    Received message:   \"width must be even\"", "",
              "      at Object.<anonymous> (src/window/width.test.ts:29:11)", "",
              "Test Suites: 1 failed, 13 passed, 14 total",
              "Tests:       2 failed, 1 skipped, 61 passed, 64 total",
              "Snapshots:   0 total", "Time:        3.284 s", ""]
    return "\n".join(lines)


def dotnet_build_errors() -> str:
    lines = ["  Determining projects to restore..."]
    for i in range(1, 21):
        lines.append(f"  Restored /work/src/Lib{i:02d}/Lib{i:02d}.csproj (in {120 + i} ms).")
    lines += ["  Lib01 -> /work/src/Lib01/bin/Debug/net8.0/Lib01.dll"]
    errors = [("Program.cs", 14, 7, "CS0103", "The name 'total' does not exist in the current context"),
              ("Program.cs", 31, 5, "CS0029", "Cannot implicitly convert type 'string' to 'int'"),
              ("Window.cs", 52, 7, "CS7036",
               "There is no argument given that corresponds to the required parameter 'width' of 'Window.Window(int)'"),
              ("Util.cs", 44, 22, "CS0165", "Use of unassigned local variable 'count'"),
              ("Util.cs", 79, 13, "CS0117", "'Math' does not contain a definition for 'RoundUp'")]
    for path, line, col, code, msg in errors:
        lines.append(f"/work/src/Lib01/{path}({line},{col}): error {code}: {msg} [/work/src/Lib01/Lib01.csproj]")
    lines += ["", "Build FAILED.", "", "      5 Error(s)", "", "Time Elapsed 00:00:04.31", ""]
    return "\n".join(lines)


def cargo_test_failures() -> str:
    lines = ["   Compiling svc v0.4.2 (/work/svc)"]
    for i in range(1, 15):
        lines.append(f"   Compiling dep{i:02d} v0.{i}.0")
    lines += ["    Finished `test` profile [unoptimized + debuginfo] target(s) in 12.41s",
              "     Running unittests src/lib.rs (target/debug/deps/svc-3f2a)", "",
              "running 31 tests"]
    for i in range(1, 15):
        lines.append(f"test window::tests::ok_{i:02d} ... ok")
    lines += ["test window::tests::rounds_up ... FAILED", "test budget::tests::rejects_zero ... FAILED", "",
              "failures:", "", "---- window::tests::rounds_up stdout ----",
              "thread 'window::tests::rounds_up' panicked at src/window.rs:81:11:",
              "assertion `left == right` failed", "  left: 79", " right: 80",
              "note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace",
              "---- budget::tests::rejects_zero stdout ----",
              "thread 'budget::tests::rejects_zero' panicked at src/budget.rs:19:3:",
              "budget 3 exceeded: got 4", "", "failures:",
              "    window::tests::rounds_up", "    budget::tests::rejects_zero", "",
              "test result: FAILED. 16 passed; 2 failed; 0 ignored; 0 measured; 0 filtered out", ""]
    return "\n".join(lines)


FILES = {
    "pytest_tracebacks.txt": pytest_tracebacks,
    "jest_failures.txt": jest_failures,
    "dotnet_build_errors.txt": dotnet_build_errors,
    "cargo_test_failures.txt": cargo_test_failures,
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify the files on disk match this generator")
    ap.add_argument("--write", action="store_true", help="write the files (preregistration only, never scores)")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    bad = 0
    for name, fn in FILES.items():
        text = fn()
        path = OUT / name
        if args.write:
            path.write_text(text, encoding="utf-8")
        if args.check:
            on_disk = path.read_text(encoding="utf-8") if path.exists() else None
            ok = on_disk == text
            bad += 0 if ok else 1
            print(f"{name:28} chars={len(text):>6} lines={len(text.splitlines()):>4} {'OK' if ok else 'MISMATCH'}")
        elif not args.check:
            print(f"{name:28} chars={len(text):>6} lines={len(text.splitlines()):>4}")
    if args.check and bad:
        print(f"{bad} file(s) do not match the generator", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
