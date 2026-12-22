import time
import unittest

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall
from hookbrake.redactor import redact_secrets


def allowed(cmd, strict=False):
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
    return check_pre_tool_firewall(ev, HookBrakeConfig(strict_policy=strict)).allowed


class TestStrictReviewFixes(unittest.TestCase):
    def test_strict_git_rules_see_global_options(self):
        for c in ["git -C r reset --hard HEAD~1", "git -c core.x=1 clean -fd", "git -C r checkout -- .",
                  "git --git-dir=.git -C r restore .", "git -C 'my repo' reset --hard", "git restore .;ls"]:
            with self.subTest(c=c):
                self.assertFalse(allowed(c, strict=True))

    def test_strict_git_benign_with_global_options_allowed(self):
        for c in ["git -C r status", "git -c core.x=1 reset --soft HEAD~1", "git -C r restore file.py", "git -C r log"]:
            with self.subTest(c=c):
                self.assertTrue(allowed(c, strict=True))

    def test_system_rm_terminators(self):
        for c in ["rm -rf /etc&&ls", "rm -rf /var;ls", "rm -rf /usr|cat", "(rm -rf /home)", "rm -rf /usr/*;ls",
                  "rm -rf '/etc';ls", 'rm -rf "/usr"&&ls', "rm -rf '/var'|cat"]:
            with self.subTest(c=c):
                self.assertFalse(allowed(c))
        for c in ["rm -rf /var/tmp/x;ls", "rm -rf /home/me/proj;ls", "rm -rf /varnish;ls", "rm -rf '/etc;x'"]:
            with self.subTest(c=c):
                self.assertTrue(allowed(c))

    def test_generic_redaction_is_linear_time(self):
        for text in ["TOKEN" * 40000, "SECRET_" * 30000, "TOKEN_" * 20000 + "="]:
            start = time.time()
            redact_secrets(text, strict=True)
            self.assertLess(time.time() - start, 2.0)

    def test_generic_redaction_still_works(self):
        out = redact_secrets("MY_DB_PASSWORD=abcdefghijklmnop12 x", strict=True)
        self.assertEqual(out.count, 1)
        self.assertNotIn("abcdefghijklmnop12", out.text)


if __name__ == "__main__":
    unittest.main()


class TestStrictPerformance(unittest.TestCase):
    def test_strict_firewall_is_bounded(self):
        """Scaling against itself, not an absolute wall clock: a loaded machine is not a regression.

        An absolute 1.0s budget measured the box's load rather than the rule layer's behaviour - the case passes in
        0.47s alone and tripped under a parallel runner. The comparison then became "100x the short form plus 200ms",
        and that turned into a flat 200ms bound, because the short form costs about 0.2ms - below what the timer can
        resolve. A correct implementation spends 0.23s on the longest of these on macOS and Windows, which is over a
        bound that was never measuring what it claimed.

        Each command is compared with the same command at half the size, in the same process, one line apart. Doubling
        the input should roughly double the work; four times the half-size cost plus a small floor is far above what
        linear matching needs and far below what an exponential rule would take, and it is a property of the code
        rather than of the machine. The clock is CPU time: wall time measures how busy the box is.
        """
        pairs = [
            ("git " + "-C " * 2000 + "x", "git " + "-C " * 1000 + "x"),
            ("git " + "-c a=b " * 700 + "reset", "git " + "-c a=b " * 350 + "reset"),
            ("env " * 1200, "env " * 600),
            ("DROP " * 900, "DROP " * 450),
        ]
        def best_of(cmd: str, runs: int = 3) -> float:
            """The cheapest of a few runs: interference (a GC pause, another job on the box) only ever adds time."""
            times = []
            for _ in range(runs):
                start = time.process_time()
                allowed(cmd, strict=True)
                times.append(time.process_time() - start)
            return min(times)

        for long_cmd, half_cmd in pairs:
            t_half = best_of(half_cmd)
            t_long = best_of(long_cmd)
            self.assertLess(t_long, 4 * t_half + 0.05,
                            f"{long_cmd[:24]!r}: {t_long:.3f}s against {t_half:.3f}s at half the size")
