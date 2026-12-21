import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hookbrake.config import HookBrakeConfig
from hookbrake.wrapper import run_wrapped_command


class TestWrapExitCodes(unittest.TestCase):
    def _run(self, cmd):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = HookBrakeConfig(home_dir=Path(tmp) / "hb")
            with mock.patch.object(sys, "stderr"), mock.patch.object(sys, "stdout"):
                return run_wrapped_command(cmd, cwd=tmp, config=cfg)

    def test_missing_command_is_127(self):
        self.assertIn(self._run(["hookbrake-no-such-command-xyz"]), (126, 127))  # 126 only if a PATH entry is not searchable

    @unittest.skipIf(os.name == "nt", "posix modes")
    def test_not_executable_is_126_without_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tool.sh")
            with open(path, "w") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
            self.assertEqual(self._run([path]), 126)

    @unittest.skipIf(os.name == "nt", "posix signals")
    def test_signal_exit_is_128_plus_signal(self):
        self.assertEqual(self._run([sys.executable, "-c", "import os,signal; os.kill(os.getpid(), signal.SIGTERM)"]), 143)


@unittest.skipIf(os.name == "nt", "posix modes")
class TestWrapLaunchClassification(unittest.TestCase):
    def _go(self, cmd, cwd, path=None):
        err = __import__("io").StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = HookBrakeConfig(home_dir=Path(tmp) / "hb")
            # mock.patch.dict restores the environment on the way out whatever happens, including an interrupt;
            # the previous save-and-restore only put PATH back when it had been set to begin with.
            with mock.patch.dict(os.environ, {"PATH": path} if path is not None else {}):
                with mock.patch.object(sys, "stderr", err), mock.patch.object(sys, "stdout"):
                    rc = run_wrapped_command(cmd, cwd=cwd, config=cfg)
        return rc, err.getvalue()

    def test_relative_path_resolves_against_child_cwd(self):
        with tempfile.TemporaryDirectory() as w:
            os.makedirs(os.path.join(w, "sub"))
            p = os.path.join(w, "sub", "tool.sh")
            with open(p, "w") as fh:
                fh.write("#!/bin/sh\n")
            os.chmod(p, 0o600)
            rc, msg = self._go(["./sub/tool.sh"], w)
            self.assertEqual(rc, 126)
            self.assertNotIn("not found", msg)

    def test_bare_name_nonexecutable_in_path_is_126(self):
        with tempfile.TemporaryDirectory() as w:
            d = os.path.join(w, "pd")
            os.makedirs(d)
            q = os.path.join(d, "mycmd2")
            open(q, "w").close()
            os.chmod(q, 0o644)
            rc, msg = self._go(["mycmd2"], w, path=d + ":/usr/bin:/bin")
            self.assertEqual(rc, 126)
            self.assertNotIn("not found", msg)

    def test_unsearchable_path_dir_never_claims_not_found(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores modes")
        with tempfile.TemporaryDirectory() as w:
            d = os.path.join(w, "pd")
            os.makedirs(d)
            q = os.path.join(d, "mycmd")
            open(q, "w").write("#!/bin/sh\n")
            os.chmod(q, 0o755)
            os.chmod(d, 0o600)
            try:
                rc, msg = self._go(["mycmd"], w, path=d + ":/usr/bin:/bin")
                rc2, msg2 = self._go(["no-such-cmd-xyz"], w, path=d + ":/usr/bin:/bin")
            finally:
                os.chmod(d, 0o755)
            self.assertEqual((rc, rc2), (126, 126))
            self.assertIn("not accessible", msg)
            self.assertNotIn("Command not found", msg2)

    def test_missing_cwd_and_missing_interpreter_are_described(self):
        with tempfile.TemporaryDirectory() as w:
            rc, msg = self._go(["echo", "x"], os.path.join(w, "nope"))
            self.assertEqual(rc, 126)
            self.assertIn("working directory", msg)
            p = os.path.join(w, "bad.sh")
            with open(p, "w") as fh:
                fh.write("#!/nonexistent/interp\n")
            os.chmod(p, 0o755)
            rc, msg = self._go([p], w)
            self.assertEqual(rc, 127)
            self.assertIn("interpreter", msg)


@unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs posix modes and a non-root user")
class TestUnsearchableCwdFailsClosed(unittest.TestCase):
    def _locked(self, w):
        locked = os.path.join(w, "locked")
        os.makedirs(locked)
        os.chmod(locked, 0)
        return locked

    def test_wrap_in_unsearchable_cwd_does_not_run_and_says_why(self):
        with tempfile.TemporaryDirectory() as w:
            locked = self._locked(w)
            err = __import__("io").StringIO()
            try:
                with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": os.path.join(w, "hb")}), mock.patch.object(sys, "stderr", err), mock.patch.object(sys, "stdout"):
                    rc = run_wrapped_command(["ls"], cwd=locked)
            finally:
                os.chmod(locked, 0o755)
            # A repo policy that cannot be read is a broken config: the guard falls back to the built-in
            # defaults and warns with the cause, so it does not refuse. Here the kernel refuses first -
            # the working directory itself is unreadable, so the child cannot start (126) - which is the
            # operating system's answer, not the guard's.
            self.assertNotEqual(rc, 2, err.getvalue())
            self.assertEqual(rc, 126, err.getvalue())
            self.assertIn("config-fallback", err.getvalue())

    def test_hook_falls_back_to_defaults_when_repo_policy_cannot_be_checked(self):
        import json
        import subprocess
        import hookbrake
        src = str(Path(hookbrake.__file__).resolve().parent.parent)
        with tempfile.TemporaryDirectory() as w:
            locked = self._locked(w)
            try:
                for command, expected in (("rm -rf /", 2), ("echo hello", 0)):
                    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": locked, "session_id": "s1"})
                    env = dict(os.environ, HOME=w, PYTHONPATH=src, HOOKBRAKE_HOME=os.path.join(w, "hb"))
                    proc = subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"], input=payload, capture_output=True, text=True, env=env)
                    self.assertEqual(proc.returncode, expected, (command, proc.stdout, proc.stderr))
                    self.assertIn("config-fallback", proc.stderr)
            finally:
                os.chmod(locked, 0o755)

    def test_missing_repo_config_is_normal(self):
        from hookbrake.config import load_config
        with tempfile.TemporaryDirectory() as w:
            load_config(w)
