"""HB-01 and HB-02: a proof covers a build and a command, and a payload the guard could not read is a hole in it."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hookbrake import hostcheck


def home():
    return Path(tempfile.mkdtemp())


class StaleProofTests(unittest.TestCase):
    """HB-01: a proof is about the build and the installed command, not about a host name."""

    def setUp(self):
        self.home = home()
        hostcheck.record_offline("claude", self.home, {"proven": True, "at": "2026-12-24T10:00:00Z",
                                                       "evidence": "deny in the host contract"})

    def test_a_fresh_proof_is_not_stale(self):
        self.assertEqual(hostcheck.verdict("claude", self.home)["state"], hostcheck.OFFLINE_ONLY)

    def test_a_proof_from_another_build_is_stale(self):
        data = hostcheck.load(self.home)
        data["hosts"]["claude"]["offline"]["environment"]["hookbrake"] = "0.5.9"
        data["hosts"]["claude"]["offline"]["environment"]["fingerprint"] = "different"
        hostcheck._save(self.home, data)
        v = hostcheck.verdict("claude", self.home)
        self.assertEqual(v["state"], hostcheck.STALE)
        self.assertIn("0.5.9", v["reason"])

    def test_a_changed_hook_command_is_stale(self):
        data = hostcheck.load(self.home)
        data["hosts"]["claude"]["offline"]["environment"]["fingerprint"] = "different"
        hostcheck._save(self.home, data)
        v = hostcheck.verdict("claude", self.home)
        self.assertEqual(v["state"], hostcheck.STALE)
        self.assertIn("hook command changed", v["reason"])

    def test_the_report_has_a_word_for_it(self):
        data = hostcheck.load(self.home)
        data["hosts"]["claude"]["offline"]["environment"]["fingerprint"] = "different"
        hostcheck._save(self.home, data)
        text = hostcheck.format_report(hostcheck.report(["claude"], self.home))
        self.assertIn("STALE PROOF", text)


class DegradedPayloadTests(unittest.TestCase):
    """HB-02: a payload the guard could not judge is recorded, and outranks an older proof."""

    def test_degraded_after_a_proof_makes_it_not_proven(self):
        h = home()
        hostcheck.record_offline("codex", h, {"proven": True, "at": "2026-12-24T10:00:00Z", "evidence": "deny"})
        self.assertEqual(hostcheck.verdict("codex", h)["state"], hostcheck.OFFLINE_ONLY)
        hostcheck.record_degraded("codex", h, "a hook payload could not be read")
        v = hostcheck.verdict("codex", h)
        self.assertEqual(v["state"], hostcheck.OFFLINE_ONLY)
        self.assertIn("could not be judged", v["reason"])

    def test_degraded_never_upgrades_anything(self):
        h = home()
        hostcheck.record_degraded("codex", h, "unmapped shape")
        self.assertEqual(hostcheck.verdict("codex", h)["state"], hostcheck.OFFLINE_ONLY)


if __name__ == "__main__":
    unittest.main()


class PayloadSizeTests(unittest.TestCase):
    """HB-02 residue: the payload read is bounded, and an oversized payload is refused and recorded."""

    def setUp(self):
        import io
        import sys as _sys
        from hookbrake import cli

        self.cli = cli
        self.old_stdin = _sys.stdin
        self.old_env = __import__("os").environ.get("HOOKBRAKE_MAX_PAYLOAD_BYTES")
        __import__("os").environ["HOOKBRAKE_MAX_PAYLOAD_BYTES"] = "64"

    def tearDown(self):
        import os
        import sys as _sys

        _sys.stdin = self.old_stdin
        if self.old_env is None:
            os.environ.pop("HOOKBRAKE_MAX_PAYLOAD_BYTES", None)
        else:
            os.environ["HOOKBRAKE_MAX_PAYLOAD_BYTES"] = self.old_env

    def _stdin(self, data: bytes):
        import io
        import sys as _sys

        stream = io.BytesIO(data)
        fake = type("S", (), {"buffer": stream, "read": lambda self, n=-1: data.decode("utf-8")})
        _sys.stdin = fake()
        return stream

    def test_a_payload_under_the_bound_is_read(self):
        self._stdin(b'{"tool_name": "Bash"}')
        self.assertIn("tool_name", self.cli._read_hook_payload())

    def test_an_oversized_payload_is_refused_without_reading_it_all(self):
        stream = self._stdin(b"x" * 4096)
        with self.assertRaises(self.cli._OversizedPayload):
            self.cli._read_hook_payload()
        self.assertEqual(stream.tell(), 65, "the read must stop at the bound, not drain the stream")

    def test_the_bound_is_configurable_and_ignores_junk(self):
        import os

        os.environ["HOOKBRAKE_MAX_PAYLOAD_BYTES"] = "1234"
        self.assertEqual(self.cli._max_payload_bytes(), 1234)
        os.environ["HOOKBRAKE_MAX_PAYLOAD_BYTES"] = "not-a-number"
        self.assertEqual(self.cli._max_payload_bytes(), self.cli.MAX_HOOK_PAYLOAD_BYTES)
        os.environ.pop("HOOKBRAKE_MAX_PAYLOAD_BYTES", None)
        self.assertEqual(self.cli._max_payload_bytes(), self.cli.MAX_HOOK_PAYLOAD_BYTES)

    def test_the_hook_refuses_an_oversized_payload_and_records_it(self):
        import argparse
        import contextlib
        import io
        import os

        tmp_home = home()
        self._stdin(b"x" * 4096)
        out = io.StringIO()
        err = io.StringIO()
        old_home = self.cli._default_home
        self.cli._default_home = lambda: tmp_home
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = self.cli._handle_hook(argparse.Namespace(harness="claude"))
        finally:
            self.cli._default_home = old_home
        self.assertEqual(code, 2, "an unchecked call is refused, not allowed")
        self.assertIn("payload-too-large", out.getvalue() + err.getvalue())
        self.assertIn("degraded", hostcheck.load(tmp_home)["hosts"]["claude"])


class LoopBreakerHonestyTests(unittest.TestCase):
    """HB-06: a block says whether it saw failures or saw nothing, and names the override."""

    def _store(self):
        import tempfile
        from hookbrake.state import StateStore

        aux = tempfile.TemporaryDirectory()
        self.addCleanup(aux.cleanup)
        return StateStore(Path(aux.name) / "state.db")

    def _block(self, store, outcome=None):
        from hookbrake.adapters import HookEvent
        from hookbrake.circuit_breaker import evaluate_pre_tool_loop
        from hookbrake.config import HookBrakeConfig

        import tempfile

        aux = tempfile.TemporaryDirectory()
        self.addCleanup(aux.cleanup)
        cfg = HookBrakeConfig(home_dir=Path(aux.name), max_identical_retries=3)
        from hookbrake.adapters import HarnessType

        event = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                          tool_input={"command": "pytest -q"}, cwd=".")
        decision = None
        for _ in range(3):
            d, a, g, t = evaluate_pre_tool_loop(event, store, cfg, git_hash="sha-fixed")
            decision = d
            if d.allowed:
                store.record_call("s", "Bash", a, g, target_key=t)
                store.attach_post_result("s", "Bash", output_hash="h", is_error=(outcome == "failure"),
                                         git_hash=g, outcome=outcome, args_hash=a)
        return decision

    def test_an_unobserved_outcome_is_not_reported_as_a_failure(self):
        d = self._block(self._store())
        self.assertFalse(d.allowed)
        self.assertIn("no observed exit status", d.reason)
        self.assertNotIn("ended in a failure", d.reason)
        self.assertIn("max_identical_retries", d.reason)

    def test_observed_failures_are_reported_as_failures(self):
        d = self._block(self._store(), outcome="failure")
        self.assertFalse(d.allowed)
        self.assertIn("ended in a failure", d.reason)
        self.assertNotIn("no observed exit status", d.reason)

    def test_an_unreadable_workspace_state_is_named(self):
        from hookbrake.adapters import HookEvent
        from hookbrake.circuit_breaker import evaluate_pre_tool_loop
        from hookbrake.config import HookBrakeConfig

        import tempfile

        aux = tempfile.TemporaryDirectory()
        self.addCleanup(aux.cleanup)
        cfg = HookBrakeConfig(home_dir=Path(aux.name), max_identical_retries=3)
        store = self._store()
        from hookbrake.adapters import HarnessType

        event = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                          tool_input={"command": "pytest -q"}, cwd=".")
        d = None
        for _ in range(3):
            d, a, g, t = evaluate_pre_tool_loop(event, store, cfg, git_hash="unknown-abc123")
            if d.allowed:
                store.record_call("s", "Bash", a, g, target_key=t)
        self.assertFalse(d.allowed)
        self.assertIn("could not be read", d.reason)


class HomeDirectoryTests(unittest.TestCase):
    """A guard that cannot find a home directory must still answer: Path.home() raises on a Windows runner."""

    def test_a_missing_home_falls_back_instead_of_raising(self):
        from unittest import mock

        from hookbrake import config

        env = {k: v for k, v in __import__("os").environ.items()
               if k not in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "HOOKBRAKE_HOME")}
        with mock.patch.object(config.Path, "home", side_effect=RuntimeError("Could not determine home directory")), \
                mock.patch.dict(__import__("os").environ, env, clear=True):
            home = config._default_home()
        self.assertIsInstance(home, Path)
        self.assertTrue(str(home))
        self.assertNotIn("~", str(home))

    def test_a_set_home_variable_is_used_when_the_platform_cannot_name_one(self):
        from unittest import mock

        from hookbrake import config

        env = {k: v for k, v in __import__("os").environ.items() if k not in ("HOOKBRAKE_HOME",)}
        env["HOME"] = "/tmp/hb-home-test"
        with mock.patch.object(config.Path, "home", side_effect=RuntimeError("no home")), \
                mock.patch.dict(__import__("os").environ, env, clear=True):
            home = config._default_home()
        self.assertIn("hookbrake", str(home))
        self.assertNotIn("~", str(home))


class WindowsLauncherTests(unittest.TestCase):
    """The Antigravity plugin launcher is a shebang script, which Windows cannot execute."""

    def test_the_launcher_name_follows_the_platform(self):
        from unittest import mock

        from hookbrake import installer

        import os as _os

        self.assertEqual(installer._launcher_name(),
                         installer.WINDOWS_LAUNCHER if _os.name == "nt" else installer.PLUGIN_LAUNCHER)
        with mock.patch.object(installer.os, "name", "nt"):
            self.assertEqual(installer._launcher_name(), installer.WINDOWS_LAUNCHER)
            command, args = installer._hook_tokens("antigravity")
        self.assertEqual(command, "./" + installer.WINDOWS_LAUNCHER)
        self.assertEqual(args, ["hook", "--harness", "antigravity"])

    def test_the_wrapper_runs_the_pinned_interpreter_on_the_script_beside_it(self):
        import sys

        from hookbrake import installer

        text = installer._windows_launcher_text()
        self.assertIn(sys.executable, text)
        self.assertIn("%~dp0" + installer.PLUGIN_LAUNCHER, text)
        self.assertIn("%*", text)
        self.assertTrue(text.startswith("@echo off"))


class RedirectEncodingTests(unittest.TestCase):
    """SEC-02 on Windows: PowerShell writes a `>` redirect as UTF-16, so a UTF-8 read never saw the token."""

    def test_a_utf16_redirect_is_decoded_and_its_token_is_redacted(self):
        from hookbrake.wrapper import _decode_redirected
        from hookbrake.redactor import redact_secrets

        token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        body = ("line of a redirected build log\n" * 50) + "GITHUB_TOKEN=" + token + "\n"
        for encoding in ("utf-16", "utf-16-le", "utf-8-sig", "utf-8"):
            with self.subTest(encoding=encoding):
                decoded = _decode_redirected(body.encode(encoding))
                self.assertIn(token, decoded, "the text was not decoded, so nothing could be redacted")
                self.assertNotIn(token, redact_secrets(decoded).text)
