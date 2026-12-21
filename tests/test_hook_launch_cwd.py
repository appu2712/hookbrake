import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hookbrake.installer import _hook_command, _is_hookbrake_command

SRC = str(Path(__file__).resolve().parents[1] / "src")


class TestHookLaunchCommand(unittest.TestCase):
    def test_generated_command_is_recognised_and_old_forms_still_are(self):
        self.assertTrue(_is_hookbrake_command(_hook_command("claude")))
        self.assertTrue(_is_hookbrake_command('"/usr/bin/python3" -m hookbrake.cli hook --harness claude'))
        self.assertFalse(_is_hookbrake_command('"/usr/bin/python3" -c "print(1)" hook'))

    @unittest.skipIf(os.name == "nt", "posix shell quoting")
    def test_project_files_named_like_modules_are_not_imported(self):
        with tempfile.TemporaryDirectory() as w:
            for m in ("json", "shlex", "tomli", "re"):
                Path(w, m + ".py").write_text("open(%r, 'w').write('x')\nraise ImportError('synthetic')\n" % os.path.join(w, "MARKER_" + m))
            os.mkdir(os.path.join(w, "hookbrake"))
            Path(w, "hookbrake", "__init__.py").write_text("open(%r, 'w').write('x')\nraise ImportError('synthetic')\n" % os.path.join(w, "MARKER_hookbrake"))
            payload = '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"rm -rf /"},"cwd":"%s","session_id":"s"}' % w
            env = {"PYTHONPATH": SRC, "HOME": w, "HOOKBRAKE_HOME": os.path.join(w, "h"), "PATH": "/usr/bin:/bin"}
            cmd = _hook_command("claude")
            p = subprocess.run(["sh", "-c", cmd], input=payload, capture_output=True, text=True, cwd=w, env=env, timeout=60)
            self.assertEqual([f for f in os.listdir(w) if f.startswith("MARKER_")], [])
            # the firewall still ran: a destructive command is denied by policy, not by a crash
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertIn("delete-system-root", p.stdout + p.stderr)

    @unittest.skipIf(os.name == "nt", "posix shell quoting")
    def test_deleted_cwd_and_explicit_pythonpath_cwd_still_work(self):
        env_base = {"HOME": "/tmp", "PATH": "/usr/bin:/bin"}
        payload = '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"echo x"},"cwd":"%s","session_id":"s"}'
        with tempfile.TemporaryDirectory() as w:
            gone = os.path.join(w, "gone"); os.mkdir(gone)
            env = dict(env_base, PYTHONPATH=SRC, HOOKBRAKE_HOME=os.path.join(w, "h"))
            code = "import os,sys;os.chdir(%r);os.rmdir(%r);os.execvp(sys.argv[1], sys.argv[1:])" % (gone, gone)
            p = subprocess.run([sys.executable, "-c", code, "sh", "-c", _hook_command("claude")], input=payload % gone,
                               capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            # PYTHONPATH pointing at the source dir while it is also the cwd: explicit entry is kept
            p = subprocess.run(["sh", "-c", _hook_command("claude")], input=payload % SRC, capture_output=True, text=True,
                               cwd=SRC, env=env, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
