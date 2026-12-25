"""Regression tests for the findings of the independent audit executed against 29adb0e (0.5.10).

One class per finding, named by the audit's ID, with the reproduction the audit printed. Each test fails on
29adb0e and passes with the fix; docs/audit/trust-readiness-register.md carries the same reproduction and
names the test.
"""
from __future__ import annotations

import base64
import unittest

from hookbrake.adapters import HookEvent, HarnessType
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall


def _event(tool: str, payload: dict, harness: HarnessType = HarnessType.CLAUDE, cwd: str = "/tmp") -> HookEvent:
    return HookEvent(harness, "pre_tool", "t", tool, payload, cwd=cwd)


def _check(cmd: str, field: str = "command", harness: HarnessType = HarnessType.CLAUDE, **cfg) -> object:
    return check_pre_tool_firewall(_event("Bash", {field: cmd}, harness), HookBrakeConfig(**cfg))


class Sec01EncodedPayloadDoesNotAllowTheOuterCommand(unittest.TestCase):
    """SEC-01: an encoded payload that decoded clean returned allow for the whole command line."""

    def test_destructive_command_before_a_clean_payload_is_denied(self):
        r = _check("rm -rf / && echo aGVsbG8= | base64 -d")
        self.assertFalse(r.allowed, "a clean encoded payload allowed the destructive command before it")
        self.assertEqual(r.rule_id, "delete-system-root")

    def test_destructive_command_after_a_clean_payload_is_denied(self):
        r = _check("echo aGVsbG8= | base64 -d && rm -rf /")
        self.assertFalse(r.allowed, "a clean encoded payload allowed the destructive command after it")
        self.assertEqual(r.rule_id, "delete-system-root")

    def test_a_clean_payload_alone_is_still_allowed(self):
        r = _check("echo aGVsbG8= | base64 -d")
        self.assertTrue(r.allowed, "the fix must not refuse a harmless decode")

    def test_a_payload_that_decodes_to_a_delete_is_still_denied(self):
        payload = base64.b64encode(b"rm -rf /").decode()
        r = _check(f"echo {payload} | base64 -d | sh")
        self.assertFalse(r.allowed)
        self.assertIn(r.rule_id, ("pipe-to-shell", "delete-system-root"))

    def test_the_payload_verdict_is_reported_in_terms_of_the_payload(self):
        payload = base64.b64encode(b"rm -rf /").decode()
        r = _check(f"echo {payload} | base64 -d && echo hi")
        self.assertFalse(r.allowed)
        self.assertIn("decodes to", r.reason)

    def test_the_strictest_verdict_wins_between_payload_and_outer_command(self):
        payload = base64.b64encode(b"rm -rf /").decode()
        r = _check(f"echo {payload} | base64 -d && echo hi")
        self.assertFalse(r.allowed)
        self.assertEqual(r.rule_id, "delete-system-root")


class Sec02RedirectedOutputIsRedactedBeforeItIsStored(unittest.TestCase):
    """SEC-02: a redirected log was compacted and written to artifacts before anything redacted it.

    Runs the real `hookbrake wrap --cmd-file` in a subprocess, because the artifact is written by the CLI
    path with its own home directory: an in-process call with only `home_dir` set writes no artifact on
    this branch, and a test that cannot reach the artifact cannot prove anything about it. The mode is
    stream: the redirect digest lives in _run_stream, and the default (hold) path has its own, redacting,
    redirect handling, so a hold-mode test would pass without the fix.
    """

    def test_a_token_in_a_redirected_log_reaches_neither_stdout_nor_artifacts(self):
        import os
        import shlex
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        src = str(Path(__file__).resolve().parent.parent / "src")
        token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        filler = "".join(f"line {i} of a redirected build log\n" for i in range(200))
        body = filler + "GITHUB_TOKEN=" + token + "\n"
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "hb-home"
            home.mkdir()
            log = Path(d) / "build.log"
            cmdfile = Path(d) / "cmd.sh"
            # The command prints nothing and writes the log itself: that is the shape the wrapper's redirect
            # digest handles (small output, big redirected file), and the path the audit exercised.
            cmdfile.write_text("printf '%s' " + shlex.quote(body) + " > " + shlex.quote(str(log)) + "\n",
                               encoding="utf-8")
            env = dict(os.environ, PYTHONPATH=src, HOOKBRAKE_HOME=str(home),
                       **{"HOOKBRAKE_DIGEST_MIN_CHARS": "0", "HOOKBRAKE_WRAP_MODE": "stream"})
            p = subprocess.run(
                [sys.executable, "-c", "import sys; from hookbrake.cli import main; sys.exit(main())",
                 "wrap", "--cmd-file", str(cmdfile)],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(p.returncode, 0, p.stderr[-800:])
            # The digest has to have run for the absence of the token to mean anything.
            self.assertIn("redirected to", p.stdout, "the redirect digest did not run, so nothing was tested")
            self.assertNotIn(token, p.stdout, "the token reached the model-visible output")
            artifacts = [q for q in (home / "artifacts").glob("**/*") if q.is_file()] \
                if (home / "artifacts").exists() else []
            self.assertTrue(artifacts, "no artifact was written, so the stored copy was not tested")
            saved = "\n".join(q.read_text(encoding="utf-8", errors="replace") for q in artifacts)
            self.assertNotIn(token, saved, "the token was written to an artifact")
            self.assertIn("<REDACTED:GITHUB_PAT:", saved, "the artifact was stored without redaction")

class Acc01TheHookPathCountsItsSavingOnce(unittest.TestCase):
    """ACC-01: post_processed and hook_accounting both carried the saving, so every total was about double."""

    def _run(self, home, output):
        import io
        import json
        import os
        import sys
        from contextlib import redirect_stderr, redirect_stdout
        from unittest import mock

        from hookbrake import cli

        event = {"hook_event_name": "PostToolUse", "session_id": "s-acc01", "tool_name": "Bash",
                 "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": output, "exitCode": 1},
                 "cwd": "."}
        out, err = io.StringIO(), io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}), \
                mock.patch.object(sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["hook"])
        return code, out.getvalue()

    def test_lifetime_saving_is_not_double_the_input(self):
        import tempfile
        from pathlib import Path

        from hookbrake.state import StateStore

        log = "\n".join([f"tests/test_mod.py::{i} FAILED" for i in range(300)]
                        + ["E   assert 0 == 1" for _ in range(300)]) + "\n"
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "hb"
            home.mkdir()
            code, _ = self._run(home, log)
            self.assertEqual(code, 0)
            stats = StateStore(home / "state.db").get_lifetime_stats()
            self.assertGreater(stats["chars_saved"], 0, "nothing was saved, so the check would be vacuous")
            self.assertLessEqual(stats["chars_saved"], len(log),
                                 "the saving is larger than the whole input: the same characters were counted twice")

    def test_the_saving_is_recorded_once_on_the_accounting_row(self):
        import sqlite3
        import tempfile
        from pathlib import Path

        log = "\n".join([f"tests/test_mod.py::{i} FAILED" for i in range(300)]
                        + ["E   assert 0 == 1" for _ in range(300)]) + "\n"
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "hb"
            home.mkdir()
            self._run(home, log)
            with sqlite3.connect(str(home / "state.db")) as conn:
                rows = dict(conn.execute(
                    "SELECT event_type, SUM(chars_saved) FROM metrics GROUP BY event_type").fetchall())
            self.assertEqual(rows.get("post_processed", 0), 0,
                             "the compaction record is carrying the saving as well as the accounting row")
            self.assertGreater(rows.get("hook_accounting", 0), 0)


class Sec03WindowsEvasions(unittest.TestCase):
    """SEC-03: PowerShell backtick evasion, system roots on other drives, and -enc payloads."""

    def _ps(self, cmd: str):
        # A PowerShell host names its command field CommandLine; that is what makes the reading PowerShell.
        return _check(cmd, field="CommandLine")

    def test_an_escaped_first_letter_does_not_hide_a_delete(self):
        r = self._ps("`Remove-Item -Recurse -Force C:\\Windows")
        self.assertFalse(r.allowed, "a backtick before the verb hid the delete")
        self.assertEqual(r.rule_id, "delete-system-root")

    def test_the_same_delete_without_the_backtick_is_unchanged(self):
        r = self._ps("Remove-Item -Recurse -Force C:\\Windows")
        self.assertFalse(r.allowed)

    def test_a_delete_inside_a_project_folder_is_still_allowed(self):
        r = self._ps("`Remove-Item -Recurse -Force C:\\temp\\x")
        self.assertTrue(r.allowed, "the lexer fix must not refuse an ordinary tree cleanup")

    def test_a_system_tree_on_another_drive_is_a_system_tree(self):
        for cmd in ("Remove-Item -Recurse -Force D:\\Windows\\System32",
                    "Remove-Item -Recurse -Force D:\\Program Files",
                    "Remove-Item -Recurse -Force d:\\Windows"):
            with self.subTest(cmd=cmd):
                r = self._ps(cmd)
                self.assertFalse(r.allowed, f"{cmd} was treated as an ordinary folder")
                self.assertEqual(r.rule_id, "delete-system-root")

    def test_an_ordinary_folder_on_another_drive_is_allowed(self):
        self.assertTrue(self._ps("Remove-Item -Recurse -Force D:\\build\\obj").allowed)


    def test_a_cmd_redirect_into_a_windows_system_file_is_denied(self):
        for cmd in ("echo x > C:\\Windows\\System32\\drivers\\etc\\hosts",
                    "echo x >> C:\\Windows\\System32\\drivers\\etc\\hosts",
                    "echo x >C:\\Windows\\win.ini"):
            with self.subTest(cmd=cmd):
                r = _check(cmd)
                self.assertFalse(r.allowed, "a redirect into a Windows system file was read as plain text")
                self.assertEqual(r.rule_id, "write-system-path")

    def test_ordinary_cmd_redirects_are_still_allowed(self):
        for cmd in ("echo hi > build.log", "dir > nul", "echo hi >> notes.txt", "tool 2>&1 | findstr x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(_check(cmd).allowed, f"{cmd} was refused")

    def test_an_encoded_command_payload_is_judged_in_its_own_dialect(self):
        payload = base64.b64encode("Remove-Item -Recurse -Force C:\\*".encode("utf-16-le")).decode()
        for cmd in (f"powershell -enc {payload}", f"powershell -EncodedCommand {payload}"):
            with self.subTest(cmd=cmd[:40]):
                r = _check(cmd)
                self.assertFalse(r.allowed, "the encoded delete was read as an unknown POSIX verb")
                self.assertEqual(r.rule_id, "delete-system-root")


if __name__ == "__main__":
    unittest.main()
