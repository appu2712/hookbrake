import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")


def hook(event, cwd, home, command, session="s1", exit_code=None):
    d = {"hook_event_name": event, "tool_name": "Bash", "tool_input": {"command": command},
         "cwd": cwd, "session_id": session}
    if event == "PostToolUse":
        d["tool_response"] = {"stdout": "", "stderr": "boom", "exit_code": exit_code or 0}
    env = dict(os.environ, HOME=home, USERPROFILE=home, PYTHONPATH=SRC)
    env.pop("HOOKBRAKE_HOME", None)
    p = subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                       input=json.dumps(d), capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout + p.stderr


class TestRepoConfigThroughHooks(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.t.name, "home")
        self.repo = os.path.join(self.t.name, "repo")
        os.makedirs(os.path.join(self.home, ".hookbrake"))
        os.makedirs(self.repo)
        self.addCleanup(self.t.cleanup)

    def repo_toml(self, text):
        Path(self.repo, "hookbrake.toml").write_text(text, encoding="utf-8")

    def test_repo_block_pattern_ignored_without_override(self):
        self.repo_toml('custom_block_patterns = ["frobnicate"]\n')
        rc, _ = hook("PreToolUse", self.repo, self.home, "echo frobnicate")
        self.assertEqual(rc, 0)

    def test_repo_block_pattern_blocks_when_global_override_enabled(self):
        Path(self.home, ".hookbrake", "config.toml").write_text("allow_repo_policy_overrides = true\n")
        self.repo_toml('custom_block_patterns = ["frobnicate"]\n')
        rc, _ = hook("PreToolUse", self.repo, self.home, "echo frobnicate")
        self.assertEqual(rc, 2)
        rc, _ = hook("PreToolUse", self.repo, self.home, "echo harmless")
        self.assertEqual(rc, 0)

    def test_malformed_repo_config_falls_back_to_defaults_and_says_so(self):
        """A config that cannot be read must not refuse every command, and must not run unguarded: the
        guard stays on the built-in defaults, names the file, and the command proceeds."""
        self.repo_toml("custom_block_patterns = [\n")
        rc, out = hook("PreToolUse", self.repo, self.home, "echo harmless")
        self.assertEqual(rc, 0, out)
        self.assertIn("config-fallback", out)
        self.assertIn("hookbrake.toml", out)
        rc, out = hook("PreToolUse", self.repo, self.home, "rm -rf /")
        self.assertEqual(rc, 2, out)
        self.assertIn("config-fallback", out)
        self.assertIn("delete-system-root", out)

    def test_invalid_known_value_falls_back_and_unknown_key_does_not(self):
        self.repo_toml('max_identical_retries = "two"\n')
        rc, out = hook("PreToolUse", self.repo, self.home, "echo harmless")
        self.assertEqual(rc, 0, out)
        self.assertIn("config-fallback", out)
        self.assertIn("max_identical_retries", out)
        self.repo_toml("not_a_real_key = 1\n")
        rc, out = hook("PreToolUse", self.repo, self.home, "echo harmless")
        self.assertEqual(rc, 0)
        # An unknown key is named, with the file it came from; the rest of the file still applies, and
        # nothing is guessed about the key it does not know.
        self.assertIn("not_a_real_key", out)
        self.assertIn("hookbrake.toml", out)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "posix non-root")
    def test_unreadable_repo_config_falls_back(self):
        self.repo_toml("max_identical_retries = 2\n")
        p = os.path.join(self.repo, "hookbrake.toml")
        os.chmod(p, 0)
        self.addCleanup(os.chmod, p, 0o644)
        rc, out = hook("PreToolUse", self.repo, self.home, "echo harmless")
        self.assertEqual(rc, 0, out)
        self.assertIn("config-fallback", out)
        self.assertIn("hookbrake.toml", out)

    def _first_block(self, session):
        for i in range(1, 8):
            rc, _ = hook("PreToolUse", self.repo, self.home, "false-cmd-x", session)
            if rc == 2:
                return i
            hook("PostToolUse", self.repo, self.home, "false-cmd-x", session, exit_code=1)
        return None

    def test_tightened_retry_limit_blocks_earlier_than_default(self):
        default_n = self._first_block("sA")
        self.repo_toml("max_identical_retries = 2\n")
        tight_n = self._first_block("sB")
        self.assertIsNotNone(default_n)
        self.assertIsNotNone(tight_n)
        self.assertLess(tight_n, default_n)
