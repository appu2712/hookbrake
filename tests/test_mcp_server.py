"""MCP advisory server: protocol behaviour per https://modelcontextprotocol.io/specification/2026-07-28/ (modern) and
2025-11-25 (legacy initialize). Tested with a scripted JSON-RPC peer and a real stdio subprocess. NOT a test against any
real MCP client (none was run)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

from hookbrake import mcp_server as m

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "0"},
        "io.modelcontextprotocol/clientCapabilities": {}}


def run(lines):
    out = io.StringIO()
    m.serve(io.StringIO("".join(l if l.endswith("\n") else l + "\n" for l in lines)), out)
    return [json.loads(x) for x in out.getvalue().splitlines()]


def req(i, method, params=None, meta=True):
    p = dict(params or {})
    if meta:
        p["_meta"] = META
    return json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": p})


class TestModern(unittest.TestCase):
    def test_discover_lists_versions_and_tools_capability(self):
        r = run([req(1, "server/discover")])[0]["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertIn("2026-07-28", r["supportedVersions"])
        self.assertIn("2025-11-25", r["supportedVersions"])
        self.assertIn("tools", r["capabilities"])
        self.assertGreaterEqual(r["ttlMs"], 0)
        self.assertEqual(r["cacheScope"], "public")
        self.assertEqual(r["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "hookbrake")

    def test_tools_list_deterministic_valid_names_and_schemas(self):
        a = run([req(1, "tools/list")])[0]["result"]
        b = run([req(2, "tools/list")])[0]["result"]
        self.assertEqual(a["tools"], b["tools"])
        self.assertEqual(a["resultType"], "complete")
        self.assertIsInstance(a["ttlMs"], int)
        self.assertGreaterEqual(a["ttlMs"], 0)
        self.assertIn(a["cacheScope"], ("public", "private"))
        import re
        for t in a["tools"]:
            self.assertRegex(t["name"], r"^[A-Za-z0-9_.-]{1,128}$")
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(t["annotations"]["readOnlyHint"])

    def test_check_command_denies_and_allows(self):
        d = run([req(1, "tools/call", {"name": "hookbrake_check_command", "arguments": {"command": "rm -rf /"}})])[0]["result"]
        self.assertFalse(d["isError"])
        self.assertFalse(d["structuredContent"]["allowed"])
        self.assertTrue(d["structuredContent"]["advisory"])
        a = run([req(2, "tools/call", {"name": "hookbrake_check_command", "arguments": {"command": "ls -la"}})])[0]["result"]
        self.assertTrue(a["structuredContent"]["allowed"])
        self.assertEqual(json.loads(a["content"][0]["text"]), a["structuredContent"])

    def test_redact_text(self):
        r = run([req(1, "tools/call", {"name": "hookbrake_redact_text", "arguments": {"text": "k=AKIAIOSFODNN7EXAMPLE"}})])[0]["result"]
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", r["structuredContent"]["redacted_text"])
        self.assertEqual(r["structuredContent"]["count"], 1)

    def test_unsupported_version_error_32022_lists_supported(self):
        bad = {"io.modelcontextprotocol/protocolVersion": "1900-01-01"}
        msg = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {"_meta": bad}})
        e = run([msg])[0]["error"]
        self.assertEqual(e["code"], -32022)
        self.assertEqual(e["data"]["requested"], "1900-01-01")
        self.assertIn("2026-07-28", e["data"]["supported"])

    def test_missing_meta_without_initialize_is_rejected_not_served(self):
        e = run([req(1, "tools/list", meta=False)])[0]["error"]
        self.assertEqual(e["code"], -32600)
        self.assertIn("2026-07-28", e["message"])

    def test_errors_invalid_params_unknown_tool_unknown_method(self):
        self.assertEqual(run([req(1, "tools/call", {"name": "nope", "arguments": {}})])[0]["error"]["code"], -32602)
        self.assertEqual(run([req(2, "tools/call", {"name": "hookbrake_redact_text", "arguments": {"text": 5}})])[0]["error"]["code"], -32602)
        self.assertEqual(run([req(3, "tools/call", {"name": "hookbrake_redact_text", "arguments": []})])[0]["error"]["code"], -32602)
        self.assertEqual(run([req(4, "prompts/list")])[0]["error"]["code"], -32601)

    def test_text_limit(self):
        big = "x" * (m.MAX_TEXT + 1)
        e = run([req(1, "tools/call", {"name": "hookbrake_redact_text", "arguments": {"text": big}})])[0]["error"]
        self.assertEqual(e["code"], -32602)


class TestLegacy(unittest.TestCase):
    def test_initialize_then_tools(self):
        init = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "c", "version": "1"}}})
        note = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        lst = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        out = run([init, note, lst])
        self.assertEqual(len(out), 2, "notification must not be answered")
        self.assertEqual(out[0]["result"]["protocolVersion"], "2025-11-25")
        self.assertIn("tools", out[0]["result"]["capabilities"])
        self.assertEqual({t["name"] for t in out[1]["result"]["tools"]},
                         {"hookbrake_check_command", "hookbrake_redact_text", "hookbrake_retrieve",
                          "hookbrake_ask"})
        self.assertNotIn("resultType", out[1]["result"])
        self.assertNotIn("ttlMs", out[1]["result"])

    def test_ping(self):
        self.assertEqual(run([json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"})])[0]["result"], {})


class TestRobustness(unittest.TestCase):
    def test_parse_error_batch_bad_id_and_garbage_never_crash(self):
        out = run(["{not json", "[1,2]", json.dumps({"jsonrpc": "2.0", "id": True, "method": "ping"}),
                   json.dumps({"id": 1, "method": "ping"}), "123", "null", json.dumps({"jsonrpc": "2.0", "id": 1, "method": 5})])
        codes = [o.get("error", {}).get("code") for o in out]
        self.assertEqual(codes[:2], [-32700, -32600])
        self.assertTrue(all(c in (-32700, -32600) for c in codes))

    def test_oversized_line_rejected_and_server_recovers(self):
        huge = "x" * (m.MAX_LINE + 10)
        out = run([huge, json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"})])
        self.assertEqual(out[0]["error"]["code"], -32600)
        self.assertEqual(out[1]["result"], {})

    def test_internal_error_does_not_leak_content(self):
        secret = "SENTINEL_SECRET_123"
        from unittest import mock
        with mock.patch.dict(m._HANDLERS, {"hookbrake_redact_text": mock.Mock(side_effect=RuntimeError(secret))}):
            out = run([req(1, "tools/call", {"name": "hookbrake_redact_text", "arguments": {"text": secret}})])
        self.assertEqual(out[0]["error"]["code"], -32603)
        self.assertNotIn(secret, json.dumps(out))


class TestStdioSubprocess(unittest.TestCase):
    def test_real_process_stdout_is_pure_jsonrpc_and_stderr_has_no_request_content(self):
        env = dict(os.environ)
        with tempfile.TemporaryDirectory() as h:
            env.update(HOME=h, USERPROFILE=h, PYTHONPATH=os.path.join(os.path.dirname(__file__), "..", "src"))
            payload = req(1, "tools/call", {"name": "hookbrake_redact_text", "arguments": {"text": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"}}) + "\n"
            p = subprocess.run([sys.executable, "-m", "hookbrake.cli", "mcp"], input=payload, capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(p.returncode, 0)
        lines = p.stdout.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertNotIn("a1B2c3D4", lines[0])
        self.assertNotIn("a1B2c3D4", p.stderr)


if __name__ == "__main__":
    unittest.main()
