import os
import time
import unittest

from hookbrake import firewall
from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import MAX_CHECKED_COMMAND_CHARS, check_pre_tool_firewall


# The budget is a wall-clock bound, so it has to scale with the machine: a shared CI runner is roughly three times
# slower than the box this was written on (0.66s against a 0.5s limit on windows-latest), and Windows is slower again.
# Scaling here rather than loosening the product keeps the number meaningful on a laptop and honest on a runner.
def budget() -> float:
    base = 0.5
    if os.name == "nt":
        base = 1.5
    if os.environ.get("CI"):
        base *= 2.0
    return base


def run(cmd, **cfg):
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
    start = time.time()
    res = check_pre_tool_firewall(ev, HookBrakeConfig(**cfg))
    return res, time.time() - start


class TestFirewallPerformance(unittest.TestCase):
    def test_git_option_prefix_is_not_exponential(self):
        for n in (40, 200, 2000):
            res, secs = run("git " + "-C " * n + "x")
            self.assertLess(secs, budget(), f"{n} -C tokens took {secs:.2f}s")
            res, secs = run("git " + "-c a=b " * n + "x")
            self.assertLess(secs, budget())

    def test_git_prefix_still_finds_commit_and_tag(self):
        key = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        for c in [f"git commit -m {key}", f"git -C r commit -m {key}", f"git -c a=b -C 'x y' tag -m {key}",
                  f"git --git-dir=.git --no-pager commit -m {key}", f"git -C a -C b commit -m {key}"]:
            with self.subTest(c=c):
                self.assertFalse(run(c)[0].allowed)
        self.assertTrue(run("git -C r status")[0].allowed)

    def test_long_input_is_bounded_and_explicit(self):
        for unit in ["rm ", "python -c ", ".env ", "cat ", "rm -rf build; "]:
            cmd = unit * (MAX_CHECKED_COMMAND_CHARS // len(unit) + 10)
            res, secs = run(cmd)
            self.assertLess(secs, 1.0 if os.name != "nt" else 2.0)
            self.assertFalse(res.allowed)
            self.assertEqual(res.rule_id, "command-too-long")
        res, secs = run("echo hi " * 100000)
        self.assertEqual(res.rule_id, "command-too-long")
        self.assertLess(secs, 0.5 if os.name != "nt" else 1.5)

    def test_under_cap_commands_are_checked_normally(self):
        res, secs = run("echo ok; " * 300)
        self.assertTrue(res.allowed)
        self.assertLess(secs, 1.0)
        res, _ = run("echo x; " * 300 + "rm -rf /;ls")
        self.assertEqual(res.rule_id, "delete-system-root")

    def test_cap_off_when_blocking_rules_disabled(self):
        res, _ = run("echo hi " * 2000, block_destructive_commands=False, block_exfiltration=False)
        self.assertTrue(res.allowed)


if __name__ == "__main__":
    unittest.main()


class TestRepeatedTokenTiming(unittest.TestCase):
    """Repeated flag tokens must not cause exponential matching (rm -rf rules, git restore, strict rules), in both profiles."""

    TOKENS = ["-rf", "-fr", "-r", "-Rf", "--force", "--recursive", "--password", "-C x", "-nd", "-rfv", "--", "x=1"]
    PREFIXES = ["rm ", "sudo rm ", "git restore ", "git clean ", "git -C x restore ", "env | grep ", "mysql ", "curl ", "git push "]

    def test_repeated_tokens_stay_fast(self):
        for strict in (False, True):
            for pre in self.PREFIXES:
                for tok in self.TOKENS:
                    for n in (40, 200, 2000):
                        cmd = (pre + (tok + " ") * n + "x")[: MAX_CHECKED_COMMAND_CHARS - 1]
                        _, secs = run(cmd, strict_policy=strict)
                        self.assertLess(secs, budget(),
                                        f"{pre!r} {tok!r} x{n} strict={strict} took {secs:.2f}s")

    def test_rm_flags_still_detected(self):
        for c in ["rm -rf /", "rm -fr /", "rm -r -f /", "rm -Rf ~", "rm --recursive --force /", "rm -rfv /;ls", "rm -rf -rf -rf /"]:
            with self.subTest(c=c):
                self.assertFalse(run(c)[0].allowed)
        for c in ["rm -rf build", "rm file.txt", "rm -v a.txt", "rm -i -v a"]:
            with self.subTest(c=c):
                self.assertTrue(run(c)[0].allowed)

    def test_cli_hook_path_is_bounded(self):
        import json, os, subprocess, sys, tempfile
        # Fresh state dir per run: a fixed HOME kept the retry state between runs and blocked the repeated command.
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = dict(os.environ, PYTHONPATH=os.path.join(os.path.dirname(__file__), "..", "src"), HOME=home.name)
        env.pop("HOOKBRAKE_DB", None)
        code = "import sys; from hookbrake.cli import main; sys.exit(main(['hook', '--harness', 'claude']))"
        for cmd, expect in (("rm " + "-rf " * 1000 + "x", 0), ("rm -rf /", 2)):
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s", "tool_input": {"command": cmd}})
            start = time.time()
            res = subprocess.run([sys.executable, "-c", code], input=payload, text=True, capture_output=True, env=env, timeout=10)
            self.assertLess(time.time() - start, 5)
            self.assertEqual(res.returncode, expect, res.stderr[-200:])
