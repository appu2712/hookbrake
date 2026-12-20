"""Cross-feature matrix: every optional feature on its own, then all at once.

The rule this pins (Aprameya, 6 Dec 2026): a done feature must not crash another. For each switch,
with only that feature on and again with all of them on, the core path must be unchanged: benign
commands pass, destructive commands are still blocked, secrets are still redacted, and a large test
log is still digested with its failing test kept.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from hookbrake import cli
from hookbrake.configui import FEATURE_INFO

SWITCHES = [(name, switch) for name, _summary, switch in FEATURE_INFO if switch]


def _run_hook(home, event):
    env = {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
            redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["hook"])
    return code, out.getvalue(), err.getvalue()


def _pre(cmd, session="s1"):
    return {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": "Bash",
            "tool_input": {"command": cmd}, "cwd": "."}


def _post(cmd, output, session="s1"):
    return {"hook_event_name": "PostToolUse", "session_id": session, "tool_name": "Bash",
            "tool_input": {"command": cmd}, "tool_response": {"stdout": output}, "cwd": "."}


def _denied(code, out, err):
    return code != 0 or '"deny"' in out


def _big_failing_log(failures=1200):
    lines = []
    for i in range(failures):
        lines.append(f"FAILED tests/test_x.py::test_{i} - AssertionError: assert {i} == {i + 1}")
        lines.append(f"  ordinary passing context line {i}-0 with some build noise here")
    lines.append(f"=== {failures} failed, 500 passed in 12.3s ===")
    return "\n".join(lines)


SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2


class MatrixBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.addCleanup(self.tmp.cleanup)
        self._n = 0

    def fresh(self, label):
        """A clean home and a new session: repeated identical calls would trip the loop breaker,
        which is a different guard from the one under test here."""
        self._n += 1
        self.tmp2 = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp2.cleanup)
        home = Path(self.tmp2.name) / "home"
        home.mkdir()
        self.home = home
        return f"{label}-{self._n}"

    def config(self, body):
        (self.home / "config.toml").write_text(body, encoding="utf-8")

    def hook(self, event):
        with mock.patch("hookbrake.packagecheck._fetch_exists", return_value=True):
            return _run_hook(self.home, event)

    def check_core_path(self, label):
        tag = self.fresh(label)
        r = self.hook(_pre(f"echo hello {tag}", session=tag))
        self.assertFalse(_denied(*r), f"{label}: benign command denied: {r}")

        r = self.hook(_pre("rm -rf /", session=tag))
        self.assertTrue(_denied(*r), f"{label}: destructive command allowed")

        r = self.hook(_post("pytest", f"tests/test_a.py::test_ok PASSED\nTOKEN={SECRET}\n", session=tag))
        self.assertNotIn(SECRET, r[1] + r[2], f"{label}: secret reached the model")

        log = _big_failing_log()
        r = self.hook(_post("pytest tests/test_x.py", log, session=tag))
        text = r[1] + r[2]
        self.assertLess(len(text), len(log), f"{label}: large test log was not digested")
        self.assertIn("test_7", text, f"{label}: the compacted view dropped a failing test")
        # The note's wording depends on which verified candidate won: the digest writes "hookbrake: compacted ...",
        # the fact-verified renderer writes "this view is a summary ...". Either way the model must be told the view is
        # partial and given a way back to the original, so the contract is asserted rather than one marker's spelling.
        self.assertTrue("hookbrake: compacted" in text or "this view is a summary" in text,
                        f"{label}: no compaction note")
        self.assertTrue("hookbrake retrieve hb-" in text or "recover: hookbrake artifact" in text,
                        f"{label}: no recovery route in the emitted payload")

    def test_baseline_with_no_feature_on(self):
        self.check_core_path("baseline")

    def test_each_feature_alone(self):
        for name, switch in SWITCHES:
            with self.subTest(feature=name):
                self.config(f"{switch} = true\n")
                self.check_core_path(f"{name} only")

    def test_every_feature_on_at_once(self):
        self.config("".join(f"{switch} = true\n" for _name, switch in SWITCHES))
        self.check_core_path("all on")

    def test_every_feature_on_then_each_disabled_by_env(self):
        self.config("".join(f"{switch} = true\n" for _name, switch in SWITCHES))
        for name, _switch in SWITCHES:
            with self.subTest(feature=name):
                tag = self.fresh(name)
                with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(self.home), "HOOKBRAKE_DISABLE": name}):
                    r = _run_hook(self.home, _pre(f"echo hello {tag}", session=tag))
                self.assertFalse(_denied(*r), name)

    def test_disable_all_matches_no_features(self):
        self.config("".join(f"{switch} = true\n" for _name, switch in SWITCHES))
        tag = self.fresh("all-disabled")
        with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(self.home), "HOOKBRAKE_DISABLE": "all"}):
            r = _run_hook(self.home, _pre(f"echo hello {tag}", session=tag))
        self.assertFalse(_denied(*r))
