"""PERF-1: resolving `~` must not run the import machinery once per operand.

`expand_tilde` imports `pwd` to find the home directory, and on Windows that import fails every time and Python does
not cache a failed import. A check that names thousands of operands asked for it thousands of times: 482,174
`find_spec` calls and 10 seconds of CPU for a 6666-word `rm` on a hosted Windows runner. The count of imports is the
property this file pins, because it is the property the cost followed.
"""
import builtins
import os
import unittest
from unittest import mock

import hookbrake.firewall as firewall
import hookbrake.syntax.resolve as resolve
from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig


def _check(command: str):
    event = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                      tool_input={"command": command})
    with mock.patch.object(firewall, "MAX_CHECKED_COMMAND_CHARS", 10 ** 9):
        return firewall.check_pre_tool_firewall(event, HookBrakeConfig(strict_policy=False))


class TildeImportCost(unittest.TestCase):
    def test_a_check_of_six_thousand_operands_imports_pwd_at_most_once(self):
        calls = []
        real_import = builtins.__import__

        def counting(name, *args, **kwargs):
            if name == "pwd":
                calls.append(name)
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", counting):
            _check("rm " * (20000 // 3))
        self.assertLessEqual(len(calls), 1,
                             f"{len(calls)} imports of pwd while judging 6666 operands, so the import runs per operand")

    def test_without_a_passwd_database_home_still_expands(self):
        """The Windows shape: no `pwd`, so `~` falls back to the environment, once per call and never by re-importing."""
        saved = resolve._pwd_module
        resolve._pwd_module = None
        try:
            self.assertEqual(resolve.expand_tilde("~/x"), os.path.expanduser("~") + "/x")
            self.assertEqual(resolve.expand_tilde("~someone/x"), "~someone/x")
        finally:
            resolve._pwd_module = saved

    def test_home_still_comes_from_the_passwd_database_when_there_is_one(self):
        module = resolve._pwd()
        if module is None:
            self.skipTest("no passwd database on this platform")
        self.assertEqual(resolve.expand_tilde("~"), module.getpwuid(os.getuid()).pw_dir)


if __name__ == "__main__":
    unittest.main()
