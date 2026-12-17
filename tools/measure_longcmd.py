"""Measure the long-command family's durations on this machine: the broken run and the solved run, per task."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_longcmd as fam  # noqa: E402


def run_suite(root: Path, timeout: float = 600.0):
    # The copy must import its own source, not whatever HookBrake this interpreter happens to have installed.
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    started = time.perf_counter()
    proc = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:randomly"], cwd=str(root),
                          capture_output=True, text=True, timeout=timeout, env=env)
    return round(time.perf_counter() - started, 2), proc.returncode, (proc.stdout or "")[-300:]


def main() -> int:
    work = Path("/tmp/hb-longcmd")
    rows = []
    for task in fam.TASKS:
        root = fam.materialise(task, work / task.name)
        broken_s, broken_code, broken_tail = run_suite(root)
        fam.solve(task, root)
        fixed_s, fixed_code, fixed_tail = run_suite(root)
        rows.append({"task": task.name, "broken_seconds": broken_s, "broken_exit": broken_code,
                     "fixed_seconds": fixed_s, "fixed_exit": fixed_code,
                     "broken_failed_as_designed": broken_code != 0, "fixed_passed": fixed_code == 0,
                     "broken_tail": broken_tail.strip().splitlines()[-1:]})
        print(json.dumps(rows[-1]), flush=True)
    durations = [r["broken_seconds"] for r in rows] + [r["fixed_seconds"] for r in rows]
    out = {"rows": rows, "durations": durations, "threshold": 10.0,
           "share_crossing_ten_seconds": round(sum(1 for d in durations if d >= 10.0) / len(durations), 3),
           "note": ("A fixture family and a duration distribution, not a finding about savings. The grading command is the "
                    "full suite, which is the shape the Rust lever needs.")}
    Path("/tmp/longcmd.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("durations", "threshold", "share_crossing_ten_seconds")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
