import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import hookbrake.config as hbconfig
from hookbrake.config import ConfigError, load_config

SRC = str(Path(hbconfig.__file__).resolve().parent.parent)
BAD_BODIES = (
    'strict_tests = "true"\n',
    'redact_secrets = "false"\n',
    "compact_threshold_chars = 0\n",
    'compact_threshold_chars = "abc"\n',
    "max_identical_retries = -5\n",
    "block_destructive_commands = 0\n",
    'custom_block_patterns = "x"\n',
    'allow_repo_policy_overrides = "true"\n',
)


def _env(home):
    env = dict(os.environ, HOME=home, USERPROFILE=home, HOOKBRAKE_HOME=os.path.join(home, "hb"))
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _write(home, body):
    os.makedirs(os.path.join(home, "hb"), exist_ok=True)
    Path(home, "hb", "config.toml").write_text(body, encoding="utf-8")


class TestGlobalConfigInvalidValueFailsClosed(unittest.TestCase):
    def test_load_config_raises_for_each_invalid_known_value(self):
        # First pass uses whatever parser the interpreter has (tomllib on 3.11+, the optional tomli on 3.10
        # if installed, otherwise the built-in simple parser); second pass forces the built-in parser.
        installed = getattr(hbconfig.tomllib, "__name__", "built-in")
        for fallback in (False, True):
            parser = "built-in" if fallback else installed
            for body in BAD_BODIES:
                with self.subTest(body=body, parser=parser), tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as w:
                    _write(h, body)
                    ctx = mock.patch.object(hbconfig, "tomllib", None) if fallback else mock.patch.object(hbconfig, "_TOMLI_BROKEN", hbconfig._TOMLI_BROKEN)
                    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": os.path.join(h, "hb")}), ctx:
                        with self.assertRaises(ConfigError):
                            load_config(w)

    def test_valid_missing_and_unknown_keys_are_unchanged(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as w:
            with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": os.path.join(h, "hb")}):
                self.assertEqual(load_config(w).max_identical_retries, 3)  # missing file is normal
                _write(h, "strict_tests = true\nmax_identical_retries = 5\ntotally_unknown = 1\n")
                cfg = load_config(w)
                self.assertIs(cfg.strict_tests, True)
                self.assertEqual(cfg.max_identical_retries, 5)

    def test_benign_hook_call_runs_on_the_defaults_and_the_wrapped_command_runs(self):
        for body in BAD_BODIES:
            with self.subTest(body=body), tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as w:
                _write(h, body)
                event = json.dumps({"hook_event_name": "PreToolUse", "session_id": "s", "tool_name": "Bash",
                                    "tool_input": {"command": "ls"}})
                p = subprocess.run([sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())",
                                    "hook", "--harness", "claude"], input=event.encode(), capture_output=True, env=_env(h), cwd=w, timeout=60)
                # An invalid value is a broken config, and a broken config falls back to the built-in
                # defaults: the guard stays active on them, the command runs, and the warning names the file
                # and the key. Refusing everything was the old rule and it bricked the agent on one typo.
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn(b"config-fallback", p.stderr)
                self.assertNotIn(b'"deny"', p.stdout, "a broken config must not deny a benign command")
                marker = os.path.join(w, "ran.txt")
                p = subprocess.run([sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())",
                                    "wrap", "--", sys.executable, "-c", f"open({marker!r},'w').write('x')"],
                                   capture_output=True, env=_env(h), cwd=w, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertTrue(os.path.exists(marker), "the wrapped command runs on the defaults")
                self.assertIn(b"config-fallback", p.stderr)

    def test_fixing_the_config_resumes_commands(self):
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as w:
            _write(h, 'strict_tests = "true"\n')
            marker = os.path.join(w, "ran.txt")
            argv = [sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())",
                    "wrap", "--", sys.executable, "-c", f"open({marker!r},'w').write('x')"]
            subprocess.run(argv, capture_output=True, env=_env(h), cwd=w, timeout=60)
            self.assertTrue(os.path.exists(marker), "the command runs on the defaults while the config is broken")
            os.remove(marker)
            _write(h, "strict_tests = true\n")
            p = subprocess.run(argv, capture_output=True, env=_env(h), cwd=w, timeout=60)
            self.assertEqual(p.returncode, 0)
            self.assertTrue(os.path.exists(marker))


    def test_post_tool_use_falls_back_to_defaults_and_reports_the_config_fallback(self):
        # Existing distinction, pinned: PreToolUse is denied, but PostToolUse still redacts with built-in
        # defaults (the configured policy, e.g. strict_policy, is not applied while the config is broken).
        key = "sk-" + "A1b2C3d4E5" * 5
        with tempfile.TemporaryDirectory() as h, tempfile.TemporaryDirectory() as w:
            _write(h, 'strict_tests = "true"\n')
            event = json.dumps({"hook_event_name": "PostToolUse", "session_id": "s", "tool_name": "Bash",
                                "tool_input": {"command": "ls"}, "tool_response": {"stdout": "a " + key + " b", "stderr": ""}})
            p = subprocess.run([sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())",
                                "hook", "--harness", "claude"], input=event.encode(), capture_output=True, env=_env(h), cwd=w, timeout=60)
            self.assertEqual(p.returncode, 0)
            self.assertIn(b"config-fallback", p.stderr)
            self.assertIn(b"Redacted", p.stdout)
            self.assertNotIn(key.encode(), p.stdout)


if __name__ == "__main__":
    unittest.main()
