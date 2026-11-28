import unittest

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall

DENY = [
    "rm -rf /;ls", "rm -rf ~;echo x", "rm -rf /*;ls", "rm -rf /|cat", "(rm -rf /)",
    "rm -rf $HOME;echo", "rm -rf / && ls", "rm -rf '/';ls", "bash -c 'rm -rf /'", "rm -rf \"$HOME\";ls", "rm -rf ~&", "rm -rf *;ls",
    "rm -rf ..;ls", "cd x && rm -rf /;ls",
]
ALLOW = [
    "rm -rf build;ls", "rm -rf /tmp/x;ls", "rm -rf './a;b'", 'rm -rf "a;b"',
    "rm -rf node_modules && ls", "rm -rf ./dist|cat", "rm -rf my~dir;ls",
    "rm -rf tmp/*;ls", "rm -rf /tmp/x/*;ls", "rm -rf $HOMEDIR;ls",
]


def allowed(cmd, **kw):
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
    return check_pre_tool_firewall(ev, HookBrakeConfig(**kw)).allowed


class TestRmTerminators(unittest.TestCase):
    def test_chained_rm_is_denied(self):
        for c in DENY:
            with self.subTest(c=c):
                self.assertFalse(allowed(c))

    def test_benign_targets_with_delimiters_stay_allowed(self):
        for c in ALLOW:
            with self.subTest(c=c):
                self.assertTrue(allowed(c))


if __name__ == "__main__":
    unittest.main()
