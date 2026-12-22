"""F1 regression: the standalone/advisory redaction surfaces honor strict_policy.

Before the fix, `hookbrake redact`, the MCP hookbrake_redact_text tool, the
audit secret scan, and the compact artifact save path called
redact_secrets() without the strict flag, so generic NAME=value secrets were
never redacted there even with strict_policy = true in the config.

Every test exercises the REAL surface (CLI subprocess, MCP handler, audit
session scan, compact artifact write): each fails on the pre-patch tree and
passes on the patched tree.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")

GENERIC = 'api_key = "sk-test-0123456789abcdef0123456789abcdef"\n'
GENERIC_SECRET = "sk-test-0123456789abcdef0123456789abcdef"
KNOWN = "connecting with AWS_SECRET_ACCESS_KEY=AKIAIOSFODNN7EXAMPLE here\n"


def _env(home):
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC
    env["HOOKBRAKE_HOME"] = str(home)
    return env


def _make_home(config_text=None):
    home = Path(tempfile.mkdtemp(prefix="hb-f1-"))
    if config_text is not None:
        (home / "config.toml").write_text(config_text)
    return home


def _cli(home, args, text=""):
    return subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", *args],
        input=text, capture_output=True, text=True, env=_env(home))


def _cli_redact(home, text, extra=()):
    proc = _cli(home, ["redact", "-", *extra], text)
    assert proc.returncode == 0, proc.stderr[:300]
    return proc.stdout


def _codex_session(path, output_text):
    recs = [
        {"type": "response_item", "payload": {"type": "function_call", "name": "shell",
                                              "arguments": '{"command": ["pytest"]}', "call_id": "0"}},
        {"type": "response_item", "payload": {"type": "function_call_output",
                                              "call_id": "0", "output": output_text}},
    ]
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n")


class RedactCLIStrict(unittest.TestCase):
    def test_cli_redact_default_config_redacts_generic(self):
        # Decision 16 Dec 2026: strict is the default, so a generic assignment is redacted with no configuration.
        out = _cli_redact(_make_home(), GENERIC)
        self.assertNotIn(GENERIC_SECRET, out)

    def test_cli_redact_loose_config_is_an_explicit_opt_out(self):
        out = _cli_redact(_make_home("strict_redaction = false\n"), GENERIC)
        self.assertIn(GENERIC_SECRET, out)

    def test_cli_redact_honors_strict_config(self):
        out = _cli_redact(_make_home("strict_policy = true\n"), GENERIC)
        self.assertNotIn(GENERIC_SECRET, out)

    def test_cli_redact_strict_flag_without_config(self):
        out = _cli_redact(_make_home(), GENERIC, extra=("--strict",))
        self.assertNotIn(GENERIC_SECRET, out)

    def test_cli_redact_known_format_always_redacted(self):
        for cfg in (None, "strict_policy = true\n"):
            out = _cli_redact(_make_home(cfg), KNOWN)
            self.assertNotIn("AKIAIOSFODNN7EXAMPLE", out)

    def test_cli_redact_bad_config_fails_closed(self):
        # invalid config: exit 1, error on stderr, NOTHING on stdout (no fail-open print)
        proc = _cli(_make_home('strict_policy = "banana"\n'), ["redact", "-"], GENERIC)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("strict_policy", proc.stderr)


class RedactMCPStrict(unittest.TestCase):
    def _mcp(self, home):
        # A patch context, started for the rest of the test and stopped by addCleanup: it restores whatever was there
        # before, including the case where HOOKBRAKE_HOME was unset, and it survives an interrupted test where a bare
        # set plus a pop in cleanup does not.
        patcher = mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        from hookbrake import mcp_server
        return mcp_server

    def test_mcp_redact_honors_strict_config(self):
        r = self._mcp(_make_home("strict_policy = true\n"))._tool_redact_text({"text": GENERIC})
        self.assertNotIn(GENERIC_SECRET, r["redacted_text"])
        self.assertGreater(r["count"], 0)

    def test_mcp_redact_default_config_redacts_generic(self):
        r = self._mcp(_make_home())._tool_redact_text({"text": GENERIC})
        self.assertGreaterEqual(r["count"], 1)

    def test_mcp_redact_bad_config_returns_config_error(self):
        r = self._mcp(_make_home('strict_policy = "banana"\n'))._tool_redact_text({"text": GENERIC})
        self.assertEqual(r.get("error"), "config_error")


class CompactArtifactStrict(unittest.TestCase):
    """compact --save-artifacts must redact with the configured strict level
    before writing the artifact (F1 site 2). Real CLI runs."""

    def _run_compact(self, home):
        proc = _cli(home, ["compact", "-", "--save-artifacts"], GENERIC * 200)
        assert proc.returncode == 0, proc.stderr[:300]
        artifacts = list((home / "artifacts").glob("*"))
        self.assertEqual(len(artifacts), 1, "expected exactly one saved artifact")
        return proc.stdout, artifacts[0].read_text(encoding='utf-8')

    def test_compact_artifact_strict_config_redacts(self):
        home = _make_home("strict_policy = true\ndigest_min_chars = 0\n")
        out, artifact = self._run_compact(home)
        self.assertNotIn(GENERIC_SECRET, artifact)
        self.assertNotIn(GENERIC_SECRET, out)

    def test_compact_artifact_default_config_redacts_generic(self):
        # digest_min_chars = 0 so the artifact is saved regardless of the compaction threshold; the redaction policy
        # under test is the default one.
        home = _make_home("digest_min_chars = 0\n")
        _, artifact = self._run_compact(home)
        self.assertNotIn(GENERIC_SECRET, artifact, "strict default must protect the stored artifact too")


class AuditSecretScanStrict(unittest.TestCase):
    """audit_sessions must count generic secrets under strict_policy (F1
    site 4). Exercises the real audit path on a codex-style session file."""

    def _audit(self, home, session):
        patcher = mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        from hookbrake import audit, config
        return audit.audit_sessions(agent="codex", target_path=session,
                                    config=config.load_config())

    def test_audit_strict_config_counts_generic_secret(self):
        home = _make_home("strict_policy = true\ndigest_min_chars = 0\n")
        session = home / "s.jsonl"
        _codex_session(session, GENERIC)
        report = self._audit(home, session)
        self.assertEqual(report.secrets_exposed, 1)

    def test_audit_default_config_counts_generic_secret(self):
        home = _make_home()
        session = home / "s.jsonl"
        _codex_session(session, GENERIC)
        report = self._audit(home, session)
        self.assertGreaterEqual(report.secrets_exposed, 1)

    def test_audit_known_format_counted_by_default(self):
        home = _make_home()
        session = home / "s.jsonl"
        _codex_session(session, KNOWN)
        report = self._audit(home, session)
        self.assertEqual(report.secrets_exposed, 1)


if __name__ == "__main__":
    unittest.main()
