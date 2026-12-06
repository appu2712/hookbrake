"""Hook latency log and report.

Each `hookbrake hook` call appends one short line (phase, milliseconds) to latency.log in the HookBrake
home. `hookbrake latency` summarises it. The time is measured inside the process, from the start of the
handler: it does not include Python start-up or import time, which the report says plainly.
Switch off with HOOKBRAKE_DISABLE=latency. Any error is ignored.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Dict, List

MAX_BYTES = 512 * 1024
KEEP_LINES = 2000


def record(home: Path, phase: str, started: float, outcome: str = "") -> None:
    ms = (time.perf_counter() - started) * 1000.0
    path = home / "latency.log"
    home.mkdir(parents=True, exist_ok=True)
    try:
        if path.exists() and path.stat().st_size > MAX_BYTES:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-KEEP_LINES:]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, f"{time.time():.0f} {phase} {ms:.1f} {outcome}\n".encode("utf-8"))
    finally:
        os.close(fd)


def _pct(vals: List[float], p: float) -> float:
    s = sorted(vals)
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


def summarize(home: Path) -> Dict[str, dict]:
    path = home / "latency.log"
    by: Dict[str, List[float]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 3:
                try:
                    by.setdefault(parts[1], []).append(float(parts[2]))
                except ValueError:
                    continue
    return {
        ph: {"calls": len(v), "p50_ms": round(_pct(v, 0.5), 1), "p95_ms": round(_pct(v, 0.95), 1), "max_ms": round(max(v), 1),
             "total_ms": round(sum(v), 1)}
        for ph, v in by.items() if v
    }
