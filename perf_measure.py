"""Throwaway measurement harness for PERF-1: what a delete of N operands costs, and where."""
import os
import sys
import time
from unittest import mock

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path.insert(0, os.path.join(ROOT, "src"))

import hookbrake.firewall as firewall            # noqa: E402
from hookbrake.adapters import HarnessType, HookEvent   # noqa: E402
from hookbrake.config import HookBrakeConfig     # noqa: E402


def cpu(fn, n):
    t = time.process_time()
    for _ in range(n):
        fn()
    return time.process_time() - t


N = 6666
probe = os.path.join(ROOT, "probe_operand")
print("platform:", os.name, sys.platform, sys.version.split()[0])
tr = cpu(lambda: os.path.realpath(probe), N)
tl = cpu(lambda: os.path.islink(probe), N)
tn = cpu(lambda: os.path.normcase(os.path.normpath(probe)), N)
print(f"realpath x{N}: {tr:.3f}s = {tr / N * 1000:.3f} ms each")
print(f"islink   x{N}: {tl:.3f}s = {tl / N * 1000:.3f} ms each")
print(f"normpath x{N}: {tn:.3f}s = {tn / N * 1000:.3f} ms each")

cmd = "rm " * (N // 3)
cfg = HookBrakeConfig(strict_policy=False)
with mock.patch.object(firewall, "MAX_CHECKED_COMMAND_CHARS", 10 ** 9):
    for label in ("warm", "run1", "run2"):
        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s",
                       tool_name="Bash", tool_input={"command": cmd})
        t = time.process_time()
        firewall.check_pre_tool_firewall(ev, cfg)
        took = time.process_time() - t
        if label != "warm":
            print(f"full check {label}: {took:.3f}s CPU = {took / N * 1000:.3f} ms/operand")
