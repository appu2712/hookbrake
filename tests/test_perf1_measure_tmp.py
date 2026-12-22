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
        stream = io.StringIO()
        pstats.Stats(profile, stream=stream).sort_stats("tottime").print_stats(10)
        for line in stream.getvalue().splitlines()[:24]:
            out("PERF1 " + line)
        raise AssertionError("\n".join(LINES))
