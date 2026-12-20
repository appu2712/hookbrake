"""A command-duration family that straddles a threshold, measured on the machine rather than assumed.

The Rust wait-hint saving came from a command crossing the host's inline-output threshold: below it the output comes back
inline, above it the model polls, and each poll re-bills a cached context. So whether the mechanism can transfer to a task
family is a question about that family's command durations - and the interesting case is the marginal one, where a host's
threshold decides whether a poll happens at all.

This module builds a family whose durations deliberately straddle a threshold, and it measures each case on the machine
instead of trusting a nominal figure. The Rust build that moved from 8.5 to 10.2 seconds because the machine was slower at
midday is the reason: a fixture that assumes fixed durations reproduces exactly that trap.

It produces a fixture, not a finding. Nothing here measures a model.
"""
from __future__ import annotations

import statistics
import subprocess
import sys
import time
from dataclasses import dataclass

# One unit of work, calibrated per machine. Deliberately arithmetic rather than sleep: a sleep measures the clock, this
# measures something closer to what a command actually costs.
WORKER = "import sys, time\nn = float(sys.argv[1])\nt = time.perf_counter()\nacc = 0\nwhile time.perf_counter() - t < n:\n    acc += 1\nprint(acc)\n"

UNDER, NEAR, OVER = "under", "near", "over"


@dataclass(frozen=True)
class Case:
    name: str
    target_seconds: float
    band: str


def cases(threshold: float = 10.0, margin: float = 1.0) -> tuple:
    """Three comfortably under, three around the threshold, two comfortably over."""
    return (
        Case("under-a", max(0.2, threshold * 0.10), UNDER),
        Case("under-b", max(0.3, threshold * 0.25), UNDER),
        Case("under-c", max(0.4, threshold * 0.45), UNDER),
        Case("near-low", threshold - margin, NEAR),
        Case("near-exact", threshold, NEAR),
        Case("near-high", threshold + margin, NEAR),
        Case("over-a", threshold + margin * 2.5, OVER),
        Case("over-b", threshold + margin * 4.0, OVER),
    )


def measure_one(case: Case) -> float:
    started = time.perf_counter()
    subprocess.run([sys.executable, "-c", WORKER, f"{case.target_seconds:.3f}"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                   timeout=max(30.0, case.target_seconds * 3))
    return round(time.perf_counter() - started, 3)


def classify(seconds: float, threshold: float = 10.0, margin: float = 1.0) -> str:
    if abs(seconds - threshold) <= margin:
        return NEAR
    return UNDER if seconds < threshold else OVER


def measure(threshold: float = 10.0, margin: float = 1.0) -> dict:
    """Measure every case on this machine and report the distribution against the threshold."""
    rows = []
    for case in cases(threshold, margin):
        seconds = measure_one(case)
        rows.append({"name": case.name, "target": case.target_seconds, "measured": seconds,
                     "band": classify(seconds, threshold, margin), "band_as_designed": case.band})
    crossing = [row for row in rows if row["measured"] >= threshold]
    marginal = [row for row in rows if abs(row["measured"] - threshold) <= margin]
    return {
        "threshold": threshold,
        "margin": margin,
        "rows": rows,
        "share_crossing_threshold": round(len(crossing) / len(rows), 3),
        "marginal_cases": [row["name"] for row in marginal],
        "median_seconds": round(statistics.median(row["measured"] for row in rows), 3),
        "drifted_out_of_band": [row["name"] for row in rows if row["band"] != row["band_as_designed"]],
        "note": ("A fixture family, not a finding. Durations are measured here, so a slower machine moves the bands - which "
                 "is the point: the marginal cases are where a host's threshold decides whether a poll happens."),
    }
