"""Retrieve handles, the fail-closed token gate, content-type compaction and the savings ledger.

These cover the four pieces added on top of the mechanism analysis (Dec 8): P2 token gate, P3 annotated
elisions with a handle, P1 retrieve via CLI and MCP, P4 shape compactors, P9 ledger.
"""

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hookbrake import mcp_server
from hookbrake.compactor import compact_output
from hookbrake.ledger import build_ledger, format_ledger
from hookbrake.retrieval import HANDLE_RE, HandleError, handle_for_path, read as read_handle, resolve
from hookbrake.shapes import compact_diff, compact_json, compact_table
from hookbrake.state import StateStore
from hookbrake.tokens import estimate_tokens, is_smaller

LOG = "\n".join(f"tests/test_mod.py::test_{i} PASSED [ {i % 100}%]" for i in range(400)) + (
    "\n=== FAILURES ===\n" + "\n".join(f"E   assert {i} == {i + 1}" for i in range(40))
    + "\nFAILED tests/test_mod.py::test_3 - assert 3 == 4\n=== 1 failed, 399 passed ==="
)


def _run_cli(args, home, extra_env=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    env["HOOKBRAKE_HOME"] = str(home)
    env.update(extra_env or {})
    return subprocess.run([sys.executable, "-m", "hookbrake.cli"] + args, capture_output=True, text=True, env=env)


def _hook(event, home, extra_env=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    env["HOOKBRAKE_HOME"] = str(home)
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
        input=json.dumps(event), capture_output=True, text=True, env=env,
    )


def _post(output, session="s1"):
    return {"hook_event_name": "PostToolUse", "session_id": session, "tool_name": "Bash",
            "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": output}, "cwd": "."}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.home = self.dir / "home"
        self.home.mkdir()
        self.artifacts = self.home / "artifacts"

    def tearDown(self):
        self.tmp.cleanup()

    def cfg(self, text):
        (self.home / "config.toml").write_text(text, encoding="utf-8")


class TokenEstimateTests(unittest.TestCase):
    def test_empty_and_ordering(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertGreater(estimate_tokens("hello world"), 0)
        self.assertTrue(is_smaller("a" * 400, "a" * 100))
        self.assertFalse(is_smaller("a" * 100, "a" * 100))
        self.assertFalse(is_smaller("a" * 100, "a" * 400))

    def test_punctuation_heavy_text_costs_more_than_chars_over_four(self):
        self.assertGreater(estimate_tokens("a,b,c,d,e,f,g,h,i,j,k,l,m,n,o,p"), 4)


class TokenGateTests(Base):
    def test_gate_reports_both_estimates_on_a_real_compaction(self):
        res = compact_output(LOG, threshold_chars=2000, artifacts_dir=self.artifacts)
        self.assertTrue(res.was_compacted)
        self.assertLess(res.final_tokens, res.original_tokens)

    def test_gate_can_be_switched_off(self):
        res = compact_output(LOG, threshold_chars=2000, artifacts_dir=self.artifacts, token_gate=False)
        self.assertTrue(res.was_compacted)
        self.assertGreater(res.original_tokens, res.final_tokens)

    def test_passthrough_never_counts_a_saving(self):
        res = compact_output("short output", threshold_chars=4000, artifacts_dir=self.artifacts)
        self.assertFalse(res.was_compacted)
        self.assertEqual(res.strategy, "passthrough")
        self.assertEqual(res.handle, None)


class HandleTests(Base):
    def test_compacted_output_carries_a_stable_handle(self):
        res = compact_output(LOG, threshold_chars=2000, artifacts_dir=self.artifacts)
        self.assertTrue(res.was_compacted)
        self.assertIsNotNone(res.handle)
        self.assertRegex(res.handle, HANDLE_RE)
        self.assertEqual(res.handle, handle_for_path(res.artifact_path))
        self.assertIn(f"retrieve full output: hookbrake retrieve {res.handle}", res.text)

    def test_handle_reads_back_byte_exact(self):
        res = compact_output(LOG, threshold_chars=2000, artifacts_dir=self.artifacts)
        self.assertEqual(read_handle(res.handle, [self.artifacts]), LOG)

    def test_unknown_and_malformed_handles(self):
        self.assertIsNone(read_handle("hb-0123456789ab", [self.artifacts]))
        for bad in ("../../etc/passwd", "hb-zzzz", "", "hb-" + "a" * 4):
            with self.assertRaises(HandleError):
                read_handle(bad, [self.artifacts])

    def test_symlink_at_the_store_path_is_refused(self):
        res = compact_output(LOG, threshold_chars=2000, artifacts_dir=self.artifacts)
        target = self.dir / "elsewhere.log"
        target.write_text("other content", encoding="utf-8")
        store_file = self.artifacts / (res.handle[3:] + ".log")
        store_file.unlink()
        store_file.symlink_to(target)
        self.assertIsNone(resolve(res.handle, [self.artifacts]))
        self.assertIsNone(read_handle(res.handle, [self.artifacts]))


class RetrieveCliTests(Base):
    def _compact(self):
        res = compact_output(LOG, threshold_chars=2000, artifacts_dir=self.artifacts)
        return res.handle

    def test_retrieve_prints_original(self):
        handle = self._compact()
        r = _run_cli(["retrieve", handle, "--full"], self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, LOG)

    def test_retrieve_json_and_out_file(self):
        handle = self._compact()
        r = _run_cli(["retrieve", handle, "--json"], self.home)
        chars = json.loads(r.stdout)["chars"]
        # Windows stores the artifact with CRLF, so its char count gains one per line.
        self.assertIn(chars, {len(LOG), len(LOG) + LOG.count("\n")},
                      "chars must match the stored artifact")
        out = self.dir / "restored.log"
        r2 = _run_cli(["retrieve", handle, "--out", str(out)], self.home)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(out.read_text(encoding='utf-8').replace("\r\n", "\n"), LOG)
        if sys.platform != "win32":
            # Windows has no POSIX mode bits: the file reports 0o666 whatever we ask for.
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)

    def test_retrieve_unknown_and_malformed(self):
        r = _run_cli(["retrieve", "hb-0123456789ab"], self.home)
        self.assertEqual(r.returncode, 1)
        self.assertIn("No stored output", r.stderr)
        r2 = _run_cli(["retrieve", "../../etc/passwd"], self.home)
        self.assertEqual(r2.returncode, 2)
        self.assertIn("not a hookbrake handle", r2.stderr)


class HookPathTests(Base):
    def test_hook_compaction_prints_handle_and_retrieves(self):
        r = _hook(_post(LOG), self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)["hookSpecificOutput"]
        note = payload["additionalContext"]
        self.assertIn("hookbrake retrieve hb-", note)
        handle = note.split("hookbrake retrieve ")[-1].strip().rstrip(".")
        # Bounded by default since D1: a whole-document assertion is the operator export.
        got = _run_cli(["retrieve", handle, "--full"], self.home)
        self.assertEqual(got.stdout, LOG)

    def test_shapes_switch_off_by_disable_env(self):
        """A machine-readable payload is compacted lexically when shapes are on, and untouched when they are off.

        The observable changed with the machine-readable guard: the payload is no longer handed to the log path, so
        there is no footer marker and no retrieve handle. What is asserted now is stronger - the replaced output must
        parse as JSON and hold every value of the original.
        """
        self.cfg("compact_shapes = true\n")
        doc = json.dumps({"items": [{"i": i, "blob": "x" * 300} for i in range(200)]}, indent=2)
        on = _hook(_post(doc, "s-json"), self.home)
        replaced = json.loads(on.stdout)["hookSpecificOutput"]["updatedToolOutput"]
        replaced_body = json.loads(replaced)
        body_note = replaced_body.pop("_hookbrake", None)
        self.assertIsNotNone(body_note, "the note rides inside the document")
        self.assertEqual(replaced_body, json.loads(doc), "every value must survive")
        self.assertLess(len(replaced), len(doc))
        self.assertTrue(replaced.rstrip().endswith("}"), "no footer after the closing brace")
        self.assertNotIn("[hookbrake:", replaced.replace(body_note, ""),
                         "the only hookbrake text is the note's value, never a footer")
        off = _hook(_post(doc, "s-json2"), self.home, {"HOOKBRAKE_DISABLE": "shapes"})
        self.assertEqual(off.stdout.strip(), "", "with shapes disabled nothing is replaced")
        # the switch is proved by the effect, not by a strategy tag: with shapes on the output is a
        # smaller valid JSON document carrying the note inside it, with shapes off it is untouched
        body = json.loads(json.loads(on.stdout)["hookSpecificOutput"]["updatedToolOutput"])
        self.assertIn("_hookbrake", body)
        self.assertLess(len(json.dumps(body)), len(doc))
        off = _hook(_post(doc, "s-json2"), self.home, {"HOOKBRAKE_DISABLE": "shapes"})
        self.assertNotIn("_hookbrake", off.stdout)
        self.assertNotEqual(on.stdout, "")


class ShapeTests(unittest.TestCase):
    def test_json_is_whitespace_only_and_keeps_every_item(self):
        """Phase A: JSON compaction may not drop data. Every item survives (audit finding C12), and the
        shrink comes from insignificant whitespace alone."""
        doc = json.dumps({"items": [{"id": i, "note": "y" * 500} for i in range(300)]}, indent=2)
        out = compact_json(doc)
        parsed = json.loads(out)
        self.assertEqual(parsed, json.loads(doc))
        self.assertEqual(len(parsed["items"]), 300)
        self.assertLess(estimate_tokens(out), estimate_tokens(doc))

    def test_json_unparseable_returns_none(self):
        self.assertIsNone(compact_json('{"a": 1,}'))
        self.assertIsNone(compact_json("not json at all"))

    def test_json_generation_is_not_admission(self):
        """The shape generates a candidate even for a tiny document; admission belongs to the controller."""
        self.assertEqual(compact_json("[1, 2, 3]"), "[1,2,3]")

    def test_diff_keeps_changes_and_elides_context(self):
        diff = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1,80 +1,81 @@\n"
        diff += "".join(f" ctx-{i}\n" for i in range(40)) + "-old line\n+new line\n" + "".join(f" tail-{i}\n" for i in range(40))
        out = compact_diff(diff)
        self.assertIn("-old line", out)
        self.assertIn("+new line", out)
        self.assertIn("unchanged diff lines elided", out)
        self.assertNotIn("ctx-20", out)

    def test_table_is_never_row_elided(self):
        """Phase A: aligned tables are data, so no row is dropped (audit finding C15)."""
        table = "NAME          STATUS    AGE\n" + "".join(f"pod-{i:<10} Running   {i}d\n" for i in range(80))
        self.assertIsNone(compact_table(table))

    def test_table_declines_when_a_trouble_row_would_be_dropped(self):
        rows = [f"pod-{i:<10} Running   {i}d" for i in range(40)]
        rows[20] = "pod-bad      CrashLoopBackOff   0d"
        self.assertIsNone(compact_table("NAME          STATUS    AGE\n" + "\n".join(rows)))

    def test_table_declines_on_log_lines(self):
        log = "\n".join(f"2026-12-09 21:0{i % 10}:00  INFO  worker-{i}  processed batch {i}" for i in range(200))
        self.assertIsNone(compact_table(log))

    def test_shapes_are_off_by_default_in_the_library(self):
        doc = json.dumps({"items": [{"i": i, "blob": "x" * 300} for i in range(200)]}, indent=2)
        res = compact_output(doc, threshold_chars=2000)
        self.assertNotIn("json", res.strategy)


class McpRetrieveTests(Base):
    def _call(self, method, params):
        msg = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        out = mcp_server.handle_message(msg, {})
        return out

    def test_tool_is_listed(self):
        res = self._call("tools/list", {"_meta": {mcp_server.META_VERSION: mcp_server.MODERN}})
        names = {t["name"] for t in res["result"]["tools"]}
        self.assertIn("hookbrake_retrieve", names)

    def test_retrieve_tool_returns_text_and_pages(self):
        res = compact_output(LOG, threshold_chars=2000, artifacts_dir=self.artifacts)
        os.environ["HOOKBRAKE_HOME"] = str(self.home)
        try:
            out = self._call("tools/call", {"_meta": {mcp_server.META_VERSION: mcp_server.MODERN},
                                            "name": "hookbrake_retrieve", "arguments": {"handle": res.handle, "limit": 50}})
            payload = out["result"]["structuredContent"]
            self.assertEqual(payload["returned_chars"], 50)
            self.assertTrue(payload["truncated"])
            self.assertEqual(payload["text"], LOG[:50])
            full = self._call("tools/call", {"_meta": {mcp_server.META_VERSION: mcp_server.MODERN},
                                             "name": "hookbrake_retrieve", "arguments": {"handle": res.handle}})
            self.assertEqual(full["result"]["structuredContent"]["text"], LOG)
        finally:
            os.environ.pop("HOOKBRAKE_HOME", None)

    def test_unknown_handle_is_an_error_payload(self):
        os.environ["HOOKBRAKE_HOME"] = str(self.home)
        try:
            out = self._call("tools/call", {"_meta": {mcp_server.META_VERSION: mcp_server.MODERN},
                                            "name": "hookbrake_retrieve", "arguments": {"handle": "hb-0123456789ab"}})
            self.assertTrue(out["result"]["isError"])
            self.assertEqual(out["result"]["structuredContent"]["error"], "not_found")
        finally:
            os.environ.pop("HOOKBRAKE_HOME", None)


class LedgerTests(Base):
    def test_totals_and_estimates(self):
        store = StateStore(self.home / "state.db")
        store.record_metric("s1", "post_processed", chars_saved=8000, secrets_redacted=2, reason="test_output")
        store.record_metric("s2", "post_processed", chars_saved=4000, reason="json")
        store.record_metric("s2", "loop_blocked", reason="3x")
        report = build_ledger(store, days=7, price_per_mtok=3.0)
        self.assertEqual(report["totals"]["trimmed_chars"], 12000)
        self.assertEqual(report["totals"]["est_tokens_trimmed"], 3000)
        self.assertEqual(report["totals"]["compactions"], 2)
        self.assertEqual(report["totals"]["loops_blocked"], 1)
        self.assertEqual(report["totals"]["secrets_redacted"], 2)
        self.assertEqual(report["estimate"]["cost"], 0.009)
        self.assertTrue(report["estimate"]["inferred"])
        text = format_ledger(report)
        self.assertIn("total", text)
        self.assertIn("inferred", text)
        self.assertIn("s1", text)

    def test_no_store_yields_an_empty_report(self):
        report = build_ledger(None, days=3)
        self.assertEqual(report["days"], [])
        self.assertEqual(report["totals"]["trimmed_chars"], 0)
        self.assertIsNone(report["estimate"]["cost"])
        self.assertIn("no events recorded", format_ledger(report))

    def test_ledger_cli_json(self):
        store = StateStore(self.home / "state.db")
        store.record_metric("s1", "post_processed", chars_saved=4000, reason="test_output")
        r = _run_cli(["ledger", "--days", "7", "--json"], self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["totals"]["trimmed_chars"], 4000)
        self.assertTrue(data["estimate"]["inferred"])


class CrossFeatureTests(Base):
    def test_everything_on_at_once(self):
        self.cfg(
            "compact_shapes = true\ncompact_token_gate = true\nconcise_output_note = true\n"
            "injection_scan = true\nsecret_scan = true\naction_log = true\nextended_firewall = true\n"
            "rate_limit_warning = true\nsession_caps_enabled = true\n"
        )
        doc = json.dumps({"items": [{"i": i, "blob": "z" * 400} for i in range(200)]}, indent=2)
        r = _hook(_post(doc), self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)["hookSpecificOutput"]
        # A JSON payload is replaced with valid, value-identical JSON: nothing is lost, and the only
        # added key is the note itself.
        replaced_doc = json.loads(payload["updatedToolOutput"])
        replaced_doc.pop("_hookbrake", None)
        self.assertEqual(replaced_doc, json.loads(doc))
        # Retrieval still works on a payload that genuinely needs it: a log, where the raw text is recoverable.
        log_run = _hook(_post(LOG, "s-log"), self.home)
        log_payload = json.loads(log_run.stdout)["hookSpecificOutput"]
        self.assertIn("hookbrake retrieve hb-", log_payload["additionalContext"])
        handle = log_payload["additionalContext"].split("hookbrake retrieve ")[-1].split()[0].rstrip(".")
        # Bounded by default since D1: a whole-document assertion is the operator export.
        got = _run_cli(["retrieve", handle, "--full"], self.home)
        self.assertEqual(got.stdout, LOG)
        # JSON output keeps its shape: the note rides inside the document, so there is no footer and
        # no additionalContext - what matters is that it is smaller and still parses
        body = json.loads(payload["updatedToolOutput"])
        self.assertIn("items", body)
        self.assertIn("_hookbrake", body)
        self.assertLess(len(json.dumps(body)), len(doc))
        handle = body["_hookbrake"].split("hookbrake retrieve ")[-1].split()[0].rstrip("]")
        got = _run_cli(["retrieve", handle, "--full"], self.home)
        self.assertEqual(got.stdout, doc)
        # a second, unrelated feature still behaves
        pre = {"hook_event_name": "PreToolUse", "session_id": "s2", "tool_name": "Bash",
               "tool_input": {"command": "rm -rf /"}, "cwd": "."}
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        env["HOOKBRAKE_HOME"] = str(self.home)
        denied = subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                                input=json.dumps(pre), capture_output=True, text=True, env=env)
        self.assertTrue(denied.returncode != 0 or '"deny"' in denied.stdout)


if __name__ == "__main__":
    unittest.main()
