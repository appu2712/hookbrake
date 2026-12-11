"""The retry guard as it ships, driven through the real hook entry point with default config.

Three sequences, the ones the guard has to tell apart:

* the same command failing with the same output, again and again: a genuine loop, blocked;
* the same command run three times and passing every time: not a loop, allowed;
* a command that fails, is fixed, then passes: not a loop, allowed.

The hook path has no exit status, so the outcome comes from the PostToolUse result the tool itself reports.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hookbrake import cli

CMD = "pytest -q"
FAILED = "FAILED tests/test_x.py::test_a - assert 1 == 2\n1 failed in 0.02s"
PASSED = "3 passed in 0.02s"


def _run_hook(home, event):
    env = {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["hook"])
    return code, out.getvalue(), err.getvalue()


def _pre(cwd, session):
    return {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": "Bash",
            "tool_input": {"command": CMD}, "cwd": str(cwd)}


def _post(cwd, session, ok, output):
    return {"hook_event_name": "PostToolUse", "session_id": session, "tool_name": "Bash",
            "tool_input": {"command": CMD}, "cwd": str(cwd),
            "tool_response": {"exitCode": 0 if ok else 1, "stdout": output, "stderr": ""}}


def _blocked(code, out, err):
    return code != 0 or '"deny"' in out or "loop-breaker" in (out + err)


class RetryGuardDefault(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.cwd = root / "proj"
        self.cwd.mkdir()
        self.home = root / "home"
        self.home.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.cwd, check=True)
        (self.cwd / "test_x.py").write_text("def test_a():\n    assert 1 == 1\n")
        subprocess.run(["git", "add", "."], cwd=self.cwd, check=True)
        subprocess.run(["git", "-c", "user.email=t@e", "-c", "user.name=t", "commit", "-qm", "i"],
                       cwd=self.cwd, check=True)

    def tearDown(self):
        self._tmp.cleanup()

    def attempt(self, ok, output, session="s1"):
        """One full pre/post pair; returns whether the pre-tool call was blocked."""
        pre = _run_hook(self.home, _pre(self.cwd, session))
        if _blocked(*pre):
            return True
        _run_hook(self.home, _post(self.cwd, session, ok, output))
        return False

    def test_genuine_failing_loop_is_blocked(self):
        results = [self.attempt(False, FAILED) for _ in range(4)]
        self.assertEqual(results, [False, False, True, True],
                         "the third identical failing call is blocked, and stays blocked")

    def test_three_passing_runs_of_the_same_command_are_allowed(self):
        results = [self.attempt(True, PASSED) for _ in range(3)]
        self.assertEqual(results, [False, False, False])

    def test_fail_then_fix_then_pass_is_allowed(self):
        self.assertFalse(self.attempt(False, FAILED))
        (self.cwd / "test_x.py").write_text("def test_a():\n    assert 2 == 2\n")
        self.assertFalse(self.attempt(True, PASSED), "the passing re-run after a fix is not a loop")
        self.assertFalse(self.attempt(True, PASSED))

    def test_same_command_failing_differently_is_not_a_loop(self):
        results = [self.attempt(False, FAILED + f"\nrun {i}") for i in range(4)]
        self.assertEqual(results, [False, False, False, False],
                         "a changing failure is progress, not a stall")

    def test_defaults_are_the_shipped_ones(self):
        from hookbrake.config import HookBrakeConfig
        cfg = HookBrakeConfig()
        self.assertEqual(cfg.max_identical_retries, 3)


if __name__ == "__main__":
    unittest.main()
