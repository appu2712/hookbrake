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
        for cmd in ["git " + "-C " * 2000 + "x", "git " + "-c a=b " * 700 + "reset", "env " * 1200, "DROP " * 900]:
            start = time.time()
            allowed(cmd, strict=True)
            self.assertLess(time.time() - start, 1.0)
