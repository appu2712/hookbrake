import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hookbrake.audit import audit_sessions
from hookbrake.cli import main
from hookbrake.config import HookBrakeConfig
from hookbrake.installer import install_hooks


class TestAuditInstallerAndCLI(unittest.TestCase):
    def test_audit_claude_and_codex_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            claude_log = p / "claude_sess.jsonl"
            big_out = ("line " * 1200) + "\nToken: " + ("ghp_" + "Z" * 30)
            claude_lines = [
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "usage": {"cache_read_input_tokens": 25000, "cache_creation_input_tokens": 0},
                        "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "pytest"}}],
                    },
                },
                {
                    "type": "user",
                    "message": {
                        "role": "user",
                        "content": [{"type": "tool_result", "content": big_out}],
                    },
                },
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "usage": {"cache_read_input_tokens": 500, "cache_creation_input_tokens": 24000},
                        "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "pytest"}}],
                    },
                },
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "pytest"}}],
                    },
                },
            ]
            claude_log.write_text("\n".join(json.dumps(x) for x in claude_lines), encoding="utf-8")

            report = audit_sessions(target_path=p, config=HookBrakeConfig(compact_threshold_chars=1000))
            self.assertEqual(report.sessions_scanned, 1)
            self.assertEqual(report.oversized_outputs, 1)
            self.assertEqual(report.secrets_exposed, 1)
            self.assertEqual(len(report.stalled_loops), 1)
            self.assertEqual(len(report.cache_breaks), 1)
            self.assertGreater(report.estimated_tokens_saved, 500)

    def test_audit_codex_rollout_json_string_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            codex_log = p / "rollout-2026.jsonl"
            lines = [
                {"type": "session_meta", "payload": {"instructions": "Follow rules A"}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "shell", "arguments": json.dumps({"command": "pytest"})}},
                {"type": "response_item", "payload": {"type": "function_call_output", "output": "failed"}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "shell", "arguments": json.dumps({"command": "pytest"})}},
                {"type": "response_item", "payload": {"type": "function_call_output", "output": "failed"}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "shell", "arguments": json.dumps({"command": "pytest"})}},
                {"type": "session_meta", "payload": {"instructions": "Follow rules B"}},
            ]
            codex_log.write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")

            report = audit_sessions(target_path=p, agent="codex")
            self.assertEqual(report.sessions_scanned, 1)
            self.assertEqual(len(report.stalled_loops), 1)
            self.assertEqual(len(report.cache_breaks), 1)

    def test_installer_idempotent_and_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            claude_settings = home / ".claude" / "settings.json"
            claude_settings.parent.mkdir(parents=True)
            claude_settings.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")

            res1 = install_hooks(claude=True, gemini=True, cursor=True, home_override=home)
            self.assertEqual(res1["claude"], "installed")
            self.assertEqual(res1["gemini"], "installed")
            self.assertEqual(res1["cursor"], "installed")
            self.assertTrue((home / ".claude" / "settings.json.hookbrake.bak").is_file())

            # Second install must not duplicate entries
            install_hooks(claude=True, home_override=home)
            loaded = json.loads(claude_settings.read_text(encoding="utf-8"))
            self.assertEqual(len(loaded["hooks"]["PreToolUse"]), 1)
            self.assertEqual(loaded["theme"], "dark")

            # Clean uninstall
            install_hooks(claude=True, uninstall=True, home_override=home)
            loaded_after = json.loads(claude_settings.read_text(encoding="utf-8"))
            self.assertNotIn("hooks", loaded_after)
            self.assertEqual(loaded_after["theme"], "dark")

    def test_cli_hook_latency_and_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "HOOKBRAKE_HOME": tmp,
                "HOOKBRAKE_DB": str(Path(tmp) / "test.db"),
            }
            payload = json.dumps({
                "hook_event_name": "PreToolUse",
                "session_id": "cli-lat",
                "cwd": tmp,
                "tool_name": "Bash",
                "tool_input": {"command": "echo hello"},
            })
            with patch.dict(os.environ, env):
                t0 = time.perf_counter()
                with patch("sys.stdin", io.StringIO(payload)), redirect_stdout(io.StringIO()):
                    code = main(["hook"])
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.assertEqual(code, 0)
                self.assertLess(elapsed_ms, 500.0)

    def test_cli_missing_file_returns_clean_exit(self):
        with patch("sys.stderr", io.StringIO()) as err:
            code = main(["compact", "does_not_exist_123.log"])
            self.assertEqual(code, 1)
            self.assertIn("File not found", err.getvalue())


if __name__ == "__main__":
    unittest.main()
