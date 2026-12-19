"""The pre-push gate: compile everything, then run the whole suite. Refuses the push if either fails.

Why this exists: twice today a mechanical edit (57 regex rewrites of `read_text()` in one minute) was pushed without the
suite being run, and once it broke three test files with a SyntaxError - a red branch on every leg, costing a full
matrix cycle. A lesson in a note is not a control. This is the control: one command, no partial mode, wired into
`git push` through `.githooks/pre-push`.

    python tools/pregate.py                 # compile + full suite (what the hook runs)
    python tools/pregate.py --compile-only  # compile only, for a quick check while editing

Exit status is 0 only when every file compiles and every test passes. Nothing is skipped to make it pass.
"""
from __future__ import annotations

import argparse
import os
import py_compile
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
TOOLS = ROOT / "tools"
CHUNKS = 10


def compile_everything() -> list:
    """Every Python file in the tree, compiled. Returns the failures, empty when all of them compile."""
    failures = []
    files = [p for d in (SRC, TESTS, TOOLS) if d.is_dir() for p in d.rglob("*.py")]
    with tempfile.TemporaryDirectory() as cache:
        for path in sorted(files):
            target = Path(cache) / (path.name + "c")
            try:
                py_compile.compile(str(path), cfile=str(target), doraise=True)
            except py_compile.PyCompileError as exc:
                failures.append(f"{path.relative_to(ROOT).as_posix()}: {exc.msg.strip().splitlines()[-1]}")
    return failures, len(files)


def _chunks() -> list:
    """Every test file, spread across the chunks largest first.

    Contiguous slices were the first version and they balanced badly: a chunk that happened to collect several heavy
    files took ninety seconds while its neighbours took twenty, and the gate was as slow as its worst chunk. Largest
    first, dealt round robin, keeps the chunks close enough that the whole gate fits in one shell call.
    """
    files = sorted((p for p in TESTS.glob("test_*.py")), key=lambda p: p.stat().st_size, reverse=True)
    chunks = [[] for _ in range(CHUNKS)]
    for i, path in enumerate(files):
        chunks[i % CHUNKS].append(str(path))
    return [" ".join(c) for c in chunks if c]


def parts() -> int:
    """How many calls this machine needs to hold the gate.

    One core cannot run the suite in one shell call, so the gate is split into parts; each part writes a marker keyed to
    the tree, and the wrapper requires every part's marker. The count is a property of the machine, not a weakening: the
    parts are disjoint slices, so the whole suite still runs exactly once across them.

    It went from four to eight on 19 December, when this box dropped to one core and a quarter of the suite stopped
    fitting in a 120-second call: a part that cannot finish inside the call is a part that is killed, and a killed part
    records no marker.
    """
    return 8 if (os.cpu_count() or 1) == 1 else 2


def _files_for(part):
    files = sorted((p for p in TESTS.glob("test_*.py")), key=lambda p: p.stat().st_size, reverse=True)
    if part is None:
        return [str(p) for p in files]
    return [str(p) for i, p in enumerate(files) if i % parts() == (part - 1)]


def run_suite(verbose: bool = True, part=None) -> int:
    """The whole suite (or one half of it). Returns the number of failing chunks.

    On one CPU the suite runs as a single process: ten parallel pytest processes competing for one core add process
    startup and contention to work that has to happen anyway, and the wall time comes out worse than serial. With more
    than one core it runs in parallel chunks, which is what makes the gate usable there.
    """
    env = dict(os.environ, PYTHONPATH=str(SRC))
    files = _files_for(part)
    cores = os.cpu_count() or 1
    if cores == 1:
        chunks = [" ".join(files)]
    else:
        n = min(CHUNKS, cores * 2)
        chunks = [" ".join(files[i::n]) for i in range(n) if files[i::n]]
    with tempfile.TemporaryDirectory() as tmp:
        procs = []
        for i, chunk in enumerate(chunks):
            log = open(Path(tmp) / f"chunk{i}.log", "w")
            procs.append((i, log, subprocess.Popen(
                [sys.executable, "-m", "pytest", *chunk.split(), "-q", "-m", "not timing"],
                cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)))
        failed = []
        for i, log, proc in procs:
            proc.wait()
            log.close()
            text = (Path(tmp) / f"chunk{i}.log").read_text(encoding="utf-8", errors="replace")
            summary = [ln for ln in text.splitlines() if " passed" in ln or " failed" in ln or " error" in ln]
            if verbose:
                print(f"  chunk {i + 1}: {summary[-1] if summary else 'no summary'}")
            if proc.returncode != 0:
                failed.append((i, text))
        for i, text in failed:
            print(f"\n--- chunk {i + 1} failed ---")
            for line in text.splitlines():
                if line.startswith(("FAILED", "ERROR")) or " failed" in line:
                    print("  " + line)
        return len(failed)


def _tree_id() -> str:
    """The exact tree the gate ran on: HEAD plus whether the working tree is dirty."""
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    return head + ("+dirty" if dirty else "")


def _marker(part) -> Path:
    return Path(tempfile.gettempdir()) / f"pregate-part{part or 'all'}.ok"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--compile-only", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    # For a shell with a two-minute ceiling: the same gate, in two halves. The wrapper and the hook always run it whole.
    ap.add_argument("--part", type=int, default=None, help="run one part of the gate (1..parts())")
    ap.add_argument("--print-parts", action="store_true",
                    help="print the parts this machine needs (1..n) for the wrapper to check, one number each")
    args = ap.parse_args(argv)
    if args.print_parts:
        # Before anything else prints: the wrapper captures this value, so a compile banner on stdout would corrupt it.
        # It prints every part, not the count. It used to print the count, and the wrapper - which loops over what it is
        # given - checked exactly one marker, the last part, while reporting that every part covered the tree.
        print(" ".join(str(n) for n in range(1, parts() + 1)))
        return 0

    print("[pregate] compiling every Python file under src/, tests/ and tools/ ...")
    failures, count = compile_everything()
    if failures:
        print(f"[pregate] REFUSED: {len(failures)} file(s) do not compile:")
        for line in failures[:20]:
            print("  " + line)
        return 1
    print(f"[pregate] {count} files compile")
    if args.compile_only:
        return 0

    print("[pregate] running the whole suite (timing tests deselected; they run serially elsewhere) ...")
    failed = run_suite(verbose=not args.quiet, part=args.part)
    if failed:
        print(f"[pregate] REFUSED: {failed} chunk(s) failed")
        return 1
    _marker(args.part).write_text(_tree_id() + "\n", encoding="utf-8")
    print("[pregate] OK: everything compiles and the suite is green")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
