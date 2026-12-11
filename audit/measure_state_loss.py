"""How many hook records does the state store lose under contention?

Runs N worker processes x M hook calls against one state directory, then compares the rows in
tool_calls with the number of calls that were made. Any gap is a lost record - which matters because
the loop breaker reads that table to decide whether a command is repeating.

Usage:
  python3 audit/measure_state_loss.py [--workers 8] [--calls 200]
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"

WORKER = r'''
import io, json, os, sys
from contextlib import redirect_stdout, redirect_stderr
from types import SimpleNamespace
sys.path.insert(0, {src!r})
from hookbrake import cli

denied = crashed = 0
for i in range({calls}):
    payload = json.dumps({{"hook_event_name": "PreToolUse",
                          "session_id": "s" + str(os.getpid()) + "-" + str(i),
                          "cwd": {cwd!r}, "tool_name": "Bash",
                          "tool_input": {{"command": "ls -la " + str(i)}}}})
    cli._read_stdin_safe = lambda p=payload: p
    o, e = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(o), redirect_stderr(e):
            code = cli._handle_hook(SimpleNamespace(harness="claude", strict_tests=False, command="hook"))
    except BaseException:
        crashed += 1
        continue
    if code not in (0, None):
        denied += 1
print(json.dumps({{"denied": denied, "crashed": crashed, "stderr": e.getvalue()[-400:]}}))
'''


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--calls", type=int, default=200)
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="hb-loss-") as tmp:
        home = os.path.join(tmp, "home")
        cwd = os.path.join(tmp, "project")
        os.makedirs(home)
        os.makedirs(cwd)
        env = dict(os.environ, HOOKBRAKE_HOME=home, PYTHONPATH=str(SRC))
        script = os.path.join(tmp, "w.py")
        Path(script).write_text(WORKER.format(src=str(SRC), calls=args.calls, cwd=cwd))

        start = time.time()
        procs = [subprocess.Popen([sys.executable, script], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) for _ in range(args.workers)]
        outs = [p.communicate(timeout=900) for p in procs]
        elapsed = time.time() - start

        expected = args.workers * args.calls
        db = Path(home) / "state.db"
        recorded = 0
        if db.exists():
            with sqlite3.connect(str(db)) as conn:
                try:
                    recorded = conn.execute("SELECT COUNT(*) FROM tool_calls").fetchone()[0]
                except sqlite3.Error:
                    recorded = -1
        stderr_lines = [e.strip() for _, e in outs if e.strip()]
        summary = [json.loads(o.strip().splitlines()[-1]) for o, _ in outs if o.strip()]
        denied = sum(s["denied"] for s in summary)
        crashed = sum(s["crashed"] for s in summary)
        print(f"workers={args.workers} calls={args.calls} expected={expected}")
        print(f"recorded={recorded} lost={expected - recorded} ({(expected - recorded) / expected:.1%})")
        print(f"denied={denied} crashed={crashed} elapsed={elapsed:.1f}s")
        print(f"stderr lines: {len(stderr_lines)}")
        for line in stderr_lines[:3]:
            print("  " + line[:200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
