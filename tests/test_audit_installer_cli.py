import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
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
                        "content": [{"type": "tool_result", "content": big_out, "is_error": True}],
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

    def test_audit_codex_system_payload_and_ping_pong(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            codex_log = p / "rollout-sys.jsonl"
            lines = [
                {"type": "response_item", "payload": {"role": "system", "content": "Rule line 1\nRule A"}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "Read", "arguments": {"path": "a.py"}}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "Bash", "arguments": {"command": "pytest"}}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "Read", "arguments": {"path": "a.py"}}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "Bash", "arguments": {"command": "pytest"}}},
                {"type": "response_item", "payload": {"role": "system", "content": "Rule line 1\nRule B"}},
            ]
            codex_log.write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
            report = audit_sessions(target_path=p, agent="codex")
            self.assertEqual(len(report.cache_breaks), 1)
            self.assertIn("+Rule B", "\n".join(report.cache_breaks[0].diff_lines))
            self.assertEqual(len(report.stalled_loops), 1)

    def test_installer_jsonc_trailing_commas_bom_and_malformed_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            claude_settings = home / ".claude" / "settings.json"
            claude_settings.parent.mkdir(parents=True)
            # Write UTF-8 BOM + // comment + trailing comma
            claude_settings.write_bytes(b'\xef\xbb\xbf// user comment\n{"theme": "dark",}\n')
            res = install_hooks(claude=True, home_override=home)
            self.assertEqual(res["claude"], "installed")

            # A malformed hookbrake.toml must fail closed with a clear ConfigError, not crash and not be skipped
            bad_toml = Path(tmp) / "hookbrake.toml"
            bad_toml.write_text("broken = [\n", encoding="utf-8")
            from hookbrake.config import ConfigError, load_config
            # A repo policy that cannot be parsed is not guessed at: ConfigError (hooks deny, wrap refuses).
            with self.assertRaises(ConfigError) as ctx:
                load_config(tmp)
            self.assertIn("repo config", str(ctx.exception))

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
            diff_text = "\n".join(report.cache_breaks[0].diff_lines)
            self.assertIn("-Follow rules A", diff_text)
            self.assertIn("+Follow rules B", diff_text)

    def test_audit_claude_prefix_line_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            claude_log = p / "claude_prefix.jsonl"
            lines = [
                {
                    "type": "assistant",
                    "system": "line1\ntime: 10:00",
                    "message": {"role": "assistant", "usage": {"cache_read_input_tokens": 5000, "cache_creation_input_tokens": 0}, "content": []},
                },
                {
                    "type": "assistant",
                    "system": "line1\ntime: 10:05",
                    "message": {"role": "assistant", "usage": {"cache_read_input_tokens": 200, "cache_creation_input_tokens": 4800}, "content": []},
                },
            ]
            claude_log.write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
            report = audit_sessions(target_path=p, agent="claude")
            self.assertEqual(len(report.cache_breaks), 1)
            diff_text = "\n".join(report.cache_breaks[0].diff_lines)
            self.assertIn("10:00", diff_text)
            self.assertIn("10:05", diff_text)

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
            loaded = json.loads(claude_settings.read_text(encoding='utf-8'))
            self.assertEqual(len(loaded["hooks"]["PreToolUse"]), 1)
            self.assertEqual(loaded["theme"], "dark")

            # Clean uninstall
            install_hooks(claude=True, uninstall=True, home_override=home)
            loaded_after = json.loads(claude_settings.read_text(encoding='utf-8'))
            self.assertNotIn("hooks", loaded_after)
            self.assertEqual(loaded_after["theme"], "dark")

    def test_cli_hook_latency_and_end_to_end(self):
        # Latency is judged against a baseline measured in this process on this machine, so a
        # slow shared runner (Windows CI has shown 1.6s for what takes ~10ms elsewhere) moves both
        # numbers and does not fail the test. The baseline is a fixed piece of file-backed sqlite
        # plus CPU work, the same kind of cost the hook pays.
        import sqlite3

        def baseline_ms(directory: Path, n: int) -> float:
            t0 = time.perf_counter()
            con = sqlite3.connect(str(directory / f"baseline{n}.db"))
            con.execute("create table t(a, b)")
            con.execute("insert into t values (1, 2)")
            con.commit()
            con.close()
            total = 0
            for k in range(200000):
                total += k * k
            return (time.perf_counter() - t0) * 1000.0

        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "HOOKBRAKE_HOME": tmp,
                "HOOKBRAKE_DB": str(Path(tmp) / "test.db"),
            }

            def run_hook(n: int) -> float:
                payload = json.dumps({
                    "hook_event_name": "PreToolUse",
                    "session_id": f"cli-lat-{n}",
                    "cwd": tmp,
                    "tool_name": "Bash",
                    "tool_input": {"command": "echo hello"},
                })
                t0 = time.perf_counter()
                with patch("sys.stdin", io.StringIO(payload)), redirect_stdout(io.StringIO()):
                    code = main(["hook"])
                elapsed = (time.perf_counter() - t0) * 1000.0
                self.assertEqual(code, 0)
                return elapsed

            with patch.dict(os.environ, env):
                cold_ms = run_hook(0)  # first call: imports, database creation
                warm_ms = min(run_hook(n) for n in range(1, 6))
                base_ms = min(baseline_ms(Path(tmp), n) for n in range(5))

            # Relative guarantee: a warm hook costs no more than 10x the baseline.
            # Measured locally: hook ~5ms, baseline ~9ms. Taking the minimum of several runs
            # drops one-off scheduler stalls.
            self.assertLess(
                warm_ms, 10.0 * base_ms,
                f"warm hook {warm_ms:.1f}ms vs baseline {base_ms:.1f}ms",
            )
            # Backstop only: the cold first call stays under a generous absolute ceiling.
            self.assertLess(cold_ms, 3000.0)

    def test_cli_missing_file_returns_clean_exit(self):
        with patch("sys.stderr", io.StringIO()) as err:
            code = main(["compact", "does_not_exist_123.log"])
            self.assertEqual(code, 1)
            self.assertIn("File not found", err.getvalue())

    def test_wrap_redacts_secrets_compacts_and_preserves_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOOKBRAKE_HOME": tmp, "HOOKBRAKE_DB": str(Path(tmp) / "wrap.db")}
            py_script = (
                "import sys; "
                "print('ok line ' * 10); "
                "[print(f'tests/t.py::test_{i} PASSED') for i in range(60)]; "
                "print('OPENAI=sk-proj-1234567890abcdefABCDEF123456'); "
                "print('FAIL: test_boom\\nAssertionError: bad', file=sys.stderr); "
                "sys.exit(3)"
            )
            with patch.dict(os.environ, env):
                out_buf, err_buf = io.StringIO(), io.StringIO()
                with redirect_stdout(out_buf), redirect_stderr(err_buf):
                    code = main(["wrap", "--threshold", "300", "--", sys.executable, "-c", py_script])
                self.assertEqual(code, 3)
                self.assertNotIn("sk-proj-1234567890abcdefABCDEF123456", out_buf.getvalue())
                self.assertIn("<REDACTED:OPENAI_KEY:", out_buf.getvalue())
                # Fifth directive, section 3: the child's stderr goes out on stderr, not folded into stdout. The
                # failure detail is still delivered, just on the stream the command wrote it to.
                self.assertIn("AssertionError: bad", err_buf.getvalue())
                self.assertNotIn("AssertionError: bad", out_buf.getvalue())
                self.assertIn("Redacted 1 secret(s)", err_buf.getvalue())

    def test_wrap_blocks_firewall_and_repeated_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOOKBRAKE_HOME": tmp, "HOOKBRAKE_DB": str(Path(tmp) / "loop.db")}
            with patch.dict(os.environ, env):
                # 1. The firewall blocks the dangerous command. Asserted on the decision path rather than by
                # wrapping it: a test that runs its own payload is the attack as soon as the rule regresses.
                from hookbrake.adapters import HarnessType, HookEvent
                from hookbrake.config import HookBrakeConfig
                from hookbrake.firewall import check_pre_tool_firewall

                verdict = check_pre_tool_firewall(
                    HookEvent(HarnessType.CLAUDE, "pre_tool", "s", "Bash", {"command": "rm -rf /"}),
                    HookBrakeConfig())
                self.assertFalse(verdict.allowed)
                # the parser's rule id; the text matcher that named it destructive-rm is gone
                self.assertEqual(verdict.rule_id, "delete-system-root")

                # 2. Loop breaker trips on 3rd identical wrapped FAILING execution (verified successes get a higher limit,
                # see test_outcome_retry)
                # Run from a self-contained temp project so the result does not depend on where the suite is checked out.
                codes = []
                work = Path(tmp) / "work"
                work.mkdir()
                (work / "a.txt").write_text("x\n")
                old_cwd = os.getcwd()
                os.chdir(work)
                try:
                    for _ in range(3):
                        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                            codes.append(main(["wrap", "--session", "wloop", "--", sys.executable, "-c", "import sys; sys.exit(1)"]))
                finally:
                    os.chdir(old_cwd)
                self.assertEqual(codes, [1, 1, 2])


if __name__ == "__main__":
    unittest.main()
