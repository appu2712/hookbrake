"""TEMPORARY measurement for PERF-1 on the runner that pays the cost. Not for merging."""
import cProfile
import io
import os
import pstats
import sys
import time
import unittest
from unittest import mock

import hookbrake.firewall as firewall
from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig

# The shapes live in the timing test itself; load that file by path so this works whether or not tests/ is a package.
import importlib.util as _ilu
import pathlib as _pathlib

_spec = _ilu.spec_from_file_location(
    "_timing_shapes", _pathlib.Path(__file__).with_name("test_firewall_linear_timing.py"))
_timing_shapes = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_timing_shapes)
SHAPES = _timing_shapes.SHAPES


LINES = []


def out(msg):
    # pytest captures at the file-descriptor level, so even sys.__stdout__ lands in its buffer. The numbers are
    # collected here and raised at the end, because a failure message is the one channel the CI log always shows.
    LINES.append(str(msg))


def cpu(fn, n):
    t = time.process_time()
    for _ in range(n):
        fn()
    return time.process_time() - t


class Perf1Measure(unittest.TestCase):
    def test_measure(self):
        n = 6666
        probe = os.path.join(os.getcwd(), "probe_operand")
        out(f"PERF1 platform={os.name} {sys.platform} python={sys.version.split()[0]} cwd={os.getcwd()}")
        tr = cpu(lambda: os.path.realpath(probe), n)
        tl = cpu(lambda: os.path.islink(probe), n)
        tn = cpu(lambda: os.path.normcase(os.path.normpath(probe)), n)
        out(f"PERF1 realpath x{n} = {tr:.3f}s ({tr / n * 1000:.3f} ms each)")
        out(f"PERF1 islink   x{n} = {tl:.3f}s ({tl / n * 1000:.3f} ms each)")
        out(f"PERF1 normpath x{n} = {tn:.3f}s ({tn / n * 1000:.3f} ms each)")

        cmd = "rm " * (n // 3)
        cfg = HookBrakeConfig(strict_policy=False)

        def event():
            return HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                             tool_input={"command": cmd})

        with mock.patch.object(firewall, "MAX_CHECKED_COMMAND_CHARS", 10 ** 9):
            firewall.check_pre_tool_firewall(event(), cfg)
            t = time.process_time()
            firewall.check_pre_tool_firewall(event(), cfg)
            took = time.process_time() - t
            out(f"PERF1 full check rm-shape = {took:.3f}s CPU = {took / n * 1000:.3f} ms/operand")
            profile = cProfile.Profile()
            profile.enable()
            firewall.check_pre_tool_firewall(event(), cfg)
            profile.disable()

        # Every shape the timing test checks, at both sizes and both strictness settings: the ceiling has to cover the
        # slowest one, so the slowest one is what has to be measured, not the shape the defect was found on.
        from hookbrake.config import HookBrakeConfig as _Cfg
        slowest = []
        with mock.patch.object(firewall, "MAX_CHECKED_COMMAND_CHARS", 10 ** 9):
            for strict in (False, True):
                cfg2 = _Cfg(strict_policy=strict)
                for name, make in SHAPES.items():
                    for size in (20000, 200000):
                        command = make(size)
                        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s",
                                       tool_name="Bash", tool_input={"command": command})
                        t0 = time.process_time()
                        firewall.check_pre_tool_firewall(ev, cfg2)
                        slowest.append((time.process_time() - t0, name, size, strict))
        slowest.sort(reverse=True)
        out(f"PERF1 slowest shapes on this runner (seconds, shape, chars, strict):")
        for took_s, name, size, strict in slowest[:6]:
            out(f"PERF1   {took_s:.3f}s  {name}  n={size}  strict={strict}")
        out(f"PERF1 MAX over all {len(slowest)} shape runs = {slowest[0][0]:.3f}s ({slowest[0][1]}, n={slowest[0][2]}, strict={slowest[0][3]})")
        stream = io.StringIO()
        pstats.Stats(profile, stream=stream).sort_stats("tottime").print_stats(10)
        for line in stream.getvalue().splitlines()[:24]:
            out("PERF1 " + line)
        raise AssertionError("\n".join(LINES))
