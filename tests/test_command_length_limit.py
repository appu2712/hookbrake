"""The command-length cap: what it denies, what it lets through, and how it can be raised.

The firewall scans the whole command, so length is a cost bound, not a safety bound. A command over the cap is
denied with a message that names the limit and how to raise it; below the cap the checks run as usual, whatever
the length.
"""

import pathlib
import tempfile
import unittest

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig, ConfigError, load_config
from hookbrake.firewall import check_pre_tool_firewall

DEFAULT = 32768
CEILING = 131072


def _ev(cmd):
    return HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                     tool_input={"command": cmd}, cwd=".")


class CommandLength(unittest.TestCase):
    def test_long_benign_command_is_allowed(self):
        cmd = "echo " + "a" * 30000
        result = check_pre_tool_firewall(_ev(cmd), HookBrakeConfig())
        self.assertTrue(result.allowed)
        self.assertNotEqual(result.rule_id, "command-too-long")

    def test_long_command_with_a_destructive_pattern_is_still_caught(self):
        # The decision is what this test is about - the destructive command is caught despite its length.
        # The rule id is the parser's now: the text matcher that produced destructive-rm is gone.
        for tail, rule in (("rm -rf /", "delete-system-root"),
                           ("cat .env", "secret-read"),
                           ("git push --force origin main", "force-push-primary")):
            with self.subTest(tail=tail):
                cmd = "echo " + "a" * 30000 + "; " + tail
                result = check_pre_tool_firewall(_ev(cmd), HookBrakeConfig())
                self.assertFalse(result.allowed)
                self.assertEqual(result.rule_id, rule)

    def test_over_the_default_cap_is_denied_and_names_the_limit_and_the_knob(self):
        cmd = "echo " + "a" * (DEFAULT + 1)
        result = check_pre_tool_firewall(_ev(cmd), HookBrakeConfig())
        self.assertFalse(result.allowed)
        self.assertEqual(result.rule_id, "command-too-long")
        self.assertIn(str(DEFAULT), result.reason)
        self.assertIn("max_checked_command_chars", result.reason)
        self.assertIn(str(CEILING), result.reason)

    def test_a_raised_cap_lets_a_longer_command_through(self):
        cfg = HookBrakeConfig(max_checked_command_chars=65536)
        allowed = check_pre_tool_firewall(_ev("echo " + "a" * 40000), cfg)
        self.assertTrue(allowed.allowed)
        denied = check_pre_tool_firewall(_ev("echo " + "a" * 70000), cfg)
        self.assertEqual(denied.rule_id, "command-too-long")
        self.assertIn("65536", denied.reason)

    def test_cap_range_is_enforced(self):
        with self.assertRaises(ConfigError):
            load_config_with(max_checked_command_chars=DEFAULT - 1)
        with self.assertRaises(ConfigError):
            load_config_with(max_checked_command_chars=CEILING + 1)
        self.assertEqual(load_config_with(max_checked_command_chars=CEILING).max_checked_command_chars, CEILING)

    def test_repo_config_cannot_change_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            home = root / "home"
            home.mkdir()
            project = root / "proj"
            project.mkdir()
            (project / "hookbrake.toml").write_text(f"max_checked_command_chars = {CEILING}\n")
            import os
            from unittest import mock
            with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)}):
                cfg = load_config(project)
            self.assertEqual(cfg.max_checked_command_chars, DEFAULT)

    def test_raising_it_beyond_the_ceiling_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as d:
            home = pathlib.Path(d) / "home"
            home.mkdir()
            (home / "config.toml").write_text(f"max_checked_command_chars = {CEILING + 1}\n")
            import os
            from unittest import mock
            with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)}):
                with self.assertRaises(ConfigError):
                    load_config(home)


def load_config_with(**values):
    """Load a config from a temp global file holding the given keys."""
    import os
    from unittest import mock
    with tempfile.TemporaryDirectory() as d:
        home = pathlib.Path(d) / "home"
        home.mkdir()
        lines = "".join(f"{k} = {v}\n" for k, v in values.items())
        (home / "config.toml").write_text(lines)
        with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)}):
            return load_config(home)


if __name__ == "__main__":
    unittest.main()
