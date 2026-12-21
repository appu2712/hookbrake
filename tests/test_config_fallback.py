"""A config file that cannot be read or parsed must neither brick the agent nor switch the guard off.

The rule: fall back to the built-in default rules, stay active on them, warn loudly with the file and the
offending key, and let the command run evaluated against the defaults. Fail-open would make corrupting the
config the way to disable the guard; fail-closed bricks the agent on one typo. Both shapes are covered:
a syntactically broken file, and a file with valid syntax and a bad value.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import hookbrake.config as hbconfig

SRC = str(Path(hbconfig.__file__).resolve().parent.parent)

BROKEN_TOML = "[section\ncompact_threshold_chars = 500\n"
BAD_VALUE = 'compact_threshold_chars = "not-an-int"\n'


def _event(command: str) -> str:
    return json.dumps({"hook_event_name": "PreToolUse", "session_id": "s", "cwd": "/tmp",
                       "tool_name": "Bash", "tool_input": {"command": command}})


def _run(home, args, stdin=None):
    env = dict(os.environ, HOME=home, USERPROFILE=home, HOOKBRAKE_HOME=os.path.join(home, "hb"))
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", *args], input=stdin, capture_output=True,
                          text=True, env=env, cwd=home, timeout=60)


def _decision(out: str):
    """The permission decision the harness reads, from the hook's JSON."""
    try:
        payload = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return ""
    return (payload.get("hookSpecificOutput") or {}).get("permissionDecision", "")


class TestConfigFallback(unittest.TestCase):
    def _home_with(self, text: str) -> str:
        home = tempfile.mkdtemp()
        hb = Path(home) / "hb"
        hb.mkdir()
        (hb / "config.toml").write_text(text, encoding="utf-8")
        return home

    def _check(self, text: str, key: str):
        home = self._home_with(text)
        # A safe command runs: the guard did not brick the agent.
        safe = _run(home, ["hook", "--harness", "claude"], _event("ls"))
        self.assertEqual(safe.returncode, 0, safe.stderr)
        self.assertNotEqual(_decision(safe.stdout), "deny", f"a broken config must not deny ls: {safe.stdout}")
        # A destructive command is still denied: the guard stayed active on the defaults.
        for command in ("rm -rf /", "rm -rf /home/someone"):
            bad = _run(home, ["hook", "--harness", "claude"], _event(command))
            self.assertEqual(_decision(bad.stdout), "deny",
                             f"{command!r} must still be denied on the default rules, got {bad.stdout!r}")
        # The warning names the file and the offending key, once.
        self.assertIn("config-fallback", safe.stderr)
        self.assertIn("config.toml", safe.stderr)
        if key:
            self.assertIn(key, safe.stderr, "the warning must name the key so the typo can be found")

    def test_a_syntactically_broken_file_falls_back_to_defaults(self):
        self._check(BROKEN_TOML, "")

    def test_a_bad_value_falls_back_to_defaults(self):
        self._check(BAD_VALUE, "compact_threshold_chars")

    def test_wrap_still_runs_the_command_on_the_defaults(self):
        home = self._home_with(BAD_VALUE)
        marker = os.path.join(home, "ran.txt")
        out = _run(home, ["wrap", "--", sys.executable, "-c",
                          f"open({marker!r},'w').write('ran')"])
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(os.path.exists(marker), "the wrapped command must still run")
        self.assertIn("config-fallback", out.stderr)
        self.assertIn("compact_threshold_chars", out.stderr)


if __name__ == "__main__":
    unittest.main()


class TestUnknownConfigKey(unittest.TestCase):
    """Row 54: valid TOML with a key the tool does not recognise warns, names the key and the file, and the
    rest of the config still applies. Silence is how a user loses a setting they think they made."""

    def test_an_unknown_key_warns_and_the_rest_still_applies(self):
        home = tempfile.mkdtemp()
        hb = Path(home) / "hb"
        hb.mkdir()
        # a real key that must still take effect, and a key that does not exist
        (hb / "config.toml").write_text("compact_threshold_chars = 7777\nno_such_setting = true\n", encoding="utf-8")
        out = _run(home, ["config", "list"], None)
        combined = out.stdout + out.stderr
        self.assertIn("no_such_setting", combined, "the warning must name the unknown key")
        self.assertIn("config.toml", combined, "the warning must name the file")
        self.assertIn("7777", combined, "the known key must still apply")
        safe = _run(home, ["hook", "--harness", "claude"], _event("ls"))
        self.assertNotEqual(_decision(safe.stdout), "deny", "an unknown key must not deny a safe command")
        bad = _run(home, ["hook", "--harness", "claude"], _event("rm -rf /"))
        self.assertEqual(_decision(bad.stdout), "deny", "the guard must still deny under a config with an unknown key")
