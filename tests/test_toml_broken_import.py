import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")


@unittest.skipIf(sys.version_info >= (3, 11), "tomllib exists on 3.11+; the optional tomli import is not used")
class TestBrokenTomliFailsClosed(unittest.TestCase):
    def test_tomli_that_raises_on_import_denies_instead_of_crashing(self):
        with tempfile.TemporaryDirectory() as w:
            shim = Path(w, "shim"); shim.mkdir()
            (shim / "tomli.py").write_text("raise RuntimeError('synthetic broken install')\n")
            repo = Path(w, "repo"); repo.mkdir()
            (repo / "hookbrake.toml").write_text("max_identical_retries = 2\n")
            code = "import sys;from hookbrake.cli import main;sys.exit(main(['hook','--harness','claude']))"
            # json.dumps, not % formatting: backslashes in a Windows path are invalid JSON escapes
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "echo x"}, "cwd": str(repo), "session_id": "s"})
            env = dict(os.environ)  # keep the parent PATH: a stripped POSIX PATH breaks Python startup on Windows
            env["PYTHONPATH"] = SRC + os.pathsep + str(shim)
            env["HOME"] = w
            env["USERPROFILE"] = w  # Windows Path.home() ignores HOME
            p = subprocess.run([sys.executable, "-c", code], input=payload, capture_output=True, text=True, env=env, timeout=60)
            # the config cannot be read, so the guard runs on the built-in defaults and says why
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("config-fallback", p.stdout + p.stderr)
            self.assertIn("tomli", p.stdout + p.stderr)
            self.assertNotIn("Traceback", p.stdout + p.stderr)
