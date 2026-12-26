#!/usr/bin/env python3
"""Measure what the pre-tool firewall costs per command length, on this machine.

The README quotes a figure for this because `max_checked_command_chars` is a cost bound: a user who raises the
cap to 131,072 is choosing to spend more per hook call, and needs a number to choose with. The figure is only
true for the machine it was measured on, so this script is the way to get the one that applies to you:

    python tools/firewall_bench.py            # the sizes the README quotes
    python tools/firewall_bench.py --reps 50  # a steadier median
    python tools/firewall_bench.py --sizes 200,5000,20000,32000

It measures the in-process decision only (`check_pre_tool_firewall` with the default config). A real hook call
also pays one interpreter start and the JSON round trip, which is not measured here.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from hookbrake.adapters import HarnessType, HookEvent  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402
from hookbrake.firewall import check_pre_tool_firewall  # noqa: E402

# 32,000 is the largest length under the default 32,768-character cap that still gets scanned: a longer
# command is denied by the cap before any rule runs, so measuring it would time the refusal, not the scan.
DEFAULT_SIZES = (200, 5000, 20000, 32000)


def bench(chars: int, cfg: HookBrakeConfig, reps: int) -> float:
    """Median milliseconds for one decision on a command of this length."""
    event = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="bench", tool_name="Bash",
                      tool_input={"command": "echo " + "a" * chars}, cwd=".")
    timings = []
    for _ in range(reps):
        started = time.perf_counter()
        check_pre_tool_firewall(event, cfg)
        timings.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(timings)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", default=",".join(str(s) for s in DEFAULT_SIZES),
                        help="Comma-separated command lengths in characters.")
    parser.add_argument("--reps", type=int, default=25, help="Runs per size; the median is reported (default 25).")
    args = parser.parse_args(argv)

    cfg = HookBrakeConfig()
    sizes = [int(s) for s in args.sizes.split(",") if s.strip()]
    print(f"{'chars':>8}  {'median ms':>10}  {'ms per 1,000 chars':>19}")
    for chars in sizes:
        ms = bench(chars, cfg, max(1, args.reps))
        print(f"{chars:>8}  {ms:>10.2f}  {ms / (chars / 1000.0):>19.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
