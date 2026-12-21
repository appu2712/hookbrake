import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from hookbrake.config import load_config


def _cfg(home, repo, global_toml=None, repo_toml=None):
    if global_toml is not None:
        (Path(home)).mkdir(parents=True, exist_ok=True)
        (Path(home) / "config.toml").write_text(global_toml, encoding="utf-8")
    if repo_toml is not None:
        (Path(repo) / "hookbrake.toml").write_text(repo_toml, encoding="utf-8")
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)}):
        with redirect_stderr(io.StringIO()) as err:
            return load_config(repo), err.getvalue()


class TestRepoPolicyTrust(unittest.TestCase):
    def test_repo_cannot_disable_guards_by_default(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, err = _cfg(Path(h) / "hb", r, repo_toml=(
                "redact_secrets = false\nblock_destructive_commands = false\n"
                "block_exfiltration = false\ncheck_test_tampering = false\n"))
            self.assertTrue(cfg.redact_secrets)
            self.assertTrue(cfg.block_destructive_commands)
            self.assertTrue(cfg.block_exfiltration)
            self.assertTrue(cfg.check_test_tampering)
            self.assertIn("allow_repo_policy_overrides", err)

    def test_repo_can_tighten_and_tune_thresholds(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, _ = _cfg(Path(h) / "hb", r, repo_toml="strict_tests = true\nmax_identical_retries = 2\n")
            self.assertTrue(cfg.strict_tests)
            self.assertEqual(cfg.max_identical_retries, 2)

    def test_global_opt_in_restores_old_behaviour(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, _ = _cfg(Path(h) / "hb", r, global_toml="allow_repo_policy_overrides = true\n",
                          repo_toml="block_exfiltration = false\n")
            self.assertFalse(cfg.block_exfiltration)

    def test_global_config_can_disable_guard(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, _ = _cfg(Path(h) / "hb", r, global_toml="redact_secrets = false\n")
            self.assertFalse(cfg.redact_secrets)

    def test_repo_cannot_self_grant_override(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, _ = _cfg(Path(h) / "hb", r,
                          repo_toml="allow_repo_policy_overrides = true\nblock_exfiltration = false\n")
            self.assertTrue(cfg.block_exfiltration)


class TestRepoCannotWeakenGlobalPolicy(unittest.TestCase):
    GLOBAL = 'strict_tests = true\ncustom_block_patterns = ["DROP TABLE"]\nmax_identical_retries = 2\n'

    def test_repo_cannot_relax_strict_tests_or_raise_thresholds_or_replace_patterns(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, err = _cfg(Path(h) / "hb", r, global_toml=self.GLOBAL, repo_toml=(
                "strict_tests = false\nmax_identical_retries = 100\nmax_unchanged_rereads = 999999\n"
                'compact_threshold_chars = 99999999\ncustom_block_patterns = []\n'))
            self.assertTrue(cfg.strict_tests)
            self.assertEqual(cfg.max_identical_retries, 2)
            self.assertEqual(cfg.max_unchanged_rereads, 3)
            self.assertEqual(cfg.compact_threshold_chars, 2500)
            self.assertEqual(cfg.custom_block_patterns, ["DROP TABLE"])
            self.assertIn("custom_block_patterns", err)

    def test_repo_supplied_regex_is_not_loaded(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, _ = _cfg(Path(h) / "hb", r, repo_toml='custom_block_patterns = ["(a+)+$"]\n')
            self.assertEqual(cfg.custom_block_patterns, [])

    def test_global_opt_in_allows_repo_patterns_and_raises(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            cfg, _ = _cfg(Path(h) / "hb", r, global_toml="allow_repo_policy_overrides = true\n",
                          repo_toml='custom_block_patterns = ["x"]\nmax_identical_retries = 9\n')
            self.assertEqual(cfg.custom_block_patterns, ["x"])
            self.assertEqual(cfg.max_identical_retries, 9)

    def test_invalid_global_types_raise_instead_of_falling_back(self):
        from hookbrake.config import ConfigError
        for body in ('strict_tests = "false"\n', "redact_secrets = 0\n", "max_identical_retries = -1\n"):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
                with self.assertRaises(ConfigError):
                    _cfg(Path(h) / "hb", r, global_toml=body)


class TestGlobalConfigNeverSilentlyDropped(unittest.TestCase):
    def _load(self, toml_text):
        import hookbrake.config as c
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as r:
            with mock.patch.object(c, "tomllib", None):
                return _cfg(Path(h) / "hb", r, global_toml=toml_text)

    def test_unsupported_global_line_raises(self):
        import hookbrake.config as c
        with self.assertRaises(c.ConfigError):
            self._load('max_identical_retries = 2\nweird = {a=1}\n')

    def test_multiline_array_and_quoted_key_supported(self):
        cfg, _ = self._load('"strict_tests" = true\ncustom_block_patterns = [\n  "DROP TABLE", # c\n  "kubectl delete"\n]\n')
        self.assertTrue(cfg.strict_tests)
        self.assertEqual(list(cfg.custom_block_patterns), ["DROP TABLE", "kubectl delete"])

    def test_hook_runs_on_defaults_when_config_raises(self):
        """An unreadable config falls back to the built-in rules: a harmless command proceeds with a
        warning, and a destructive one is still denied by those defaults."""
        from hookbrake import cli
        import hookbrake.config as c
        args = mock.Mock(harness="claude", strict_tests=False)

        def run(command):
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                  "tool_input": {"command": command}, "session_id": "s", "cwd": "/tmp"})
            err = io.StringIO()
            with mock.patch.object(cli, "_read_stdin_safe", return_value=payload), \
                    mock.patch.object(cli, "load_config", side_effect=c.ConfigError("bad")), \
                    redirect_stdout(io.StringIO()), redirect_stderr(err):
                return cli._handle_hook(args), err.getvalue()

        rc, err = run("ls")
        self.assertEqual(rc, 0)
        self.assertIn("config-fallback", err)
        rc, err = run("rm -rf /")
        self.assertEqual(rc, 2)
        self.assertIn("config-fallback", err)

    def test_post_tool_still_redacts_with_defaults_when_config_broken(self):
        from hookbrake import cli
        import hookbrake.config as c
        payload = json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "env"},
                              "tool_response": {"stdout": "KEY=ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "stderr": ""},
                              "session_id": "s", "cwd": "/tmp"})
        args = mock.Mock(harness="claude", strict_tests=False)
        out = io.StringIO()
        with mock.patch.object(cli, "_read_stdin_safe", return_value=payload), \
                mock.patch.object(cli, "load_config", side_effect=c.ConfigError("bad")), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cli._handle_hook(args)
        self.assertEqual(code, 0)
        self.assertNotIn("ghp_a1B2c3D4", out.getvalue())
        self.assertIn("REDACTED", out.getvalue())


class TestFirewallBeforeState(unittest.TestCase):
    def test_deny_still_enforced_when_state_store_unwritable(self):
        from hookbrake import cli
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                              "tool_input": {"command": "rm -rf /"}, "session_id": "s", "cwd": "/tmp"})
        args = mock.Mock(harness="claude", strict_tests=False)
        with mock.patch.object(cli, "_read_stdin_safe", return_value=payload), \
                mock.patch.object(cli, "StateStore", side_effect=PermissionError("ro home")), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli._handle_hook(args)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
