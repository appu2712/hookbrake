"""Offline fixture tests for experiment/validate_run.py (protocol v5.7 checks).

Every reviewer-reproduced false-valid/fail-open case has a negative fixture here.

Repaired 2026-11-29: the fixtures predated validator v5.4/v5.7 (required
meta.hook_loading / meta.hooks_registered / meta.provenance / debug.log,
run-dir cmds/ archive + meta.live_cmds_dir binding, phase-grouped recording
schema, recording_args/original-mode removal). The v5.3-era "original mode"
positive test is REMOVED: v5.7 has no original mode and no g2 escape hatch;
its reviewer's-case negatives are kept in current-rule form. The validator
itself is unchanged.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from validate_run import validate  # noqa: E402

PINNED = "gemini-3.8-flash"
UTIL = ["gemini-3.1-flash-lite"]
ORIG = "pytest -q | tail -5"
LIVE_CMDS_DIR = "/tmp/hb-run-fixture/cmds"
CMD_FILE = f"{LIVE_CMDS_DIR}/cmd-0001-1.sh"
WRAP_CMD = f"hookbrake wrap --cmd-file '{CMD_FILE}'"
HOOK_LOADING = "user-settings, workspace untrusted"


def stats(models):
    return {"models": models, "tools": {"totalCalls": 1, "totalSuccess": 1, "totalFail": 0}}


def model(req=3, err=0, roles=None, tokens_total=15):
    m = {"api": {"totalRequests": req, "totalErrors": err, "totalLatencyMs": 100},
         "tokens": {"input": 10, "prompt": 10, "candidates": 5, "total": tokens_total,
                    "cached": 0, "thoughts": 0, "tool": 0}}
    if roles:
        m["roles"] = {r: {"totalRequests": 1, "totalLatencyMs": 1,
                          "tokens": {"prompt": 1, "candidates": 1, "total": 2, "cached": 0,
                                     "thoughts": 0, "tool": 0, "input": 1}}
                      for r in roles}
    return m


def shell_group(call_id, scheduled_cmd, terminal_cmd, terminal_status="success"):
    """v5.7 phase-grouped recording entry: one scheduled snapshot, one terminal."""
    return {"tool_call_id": call_id, "name": "run_shell_command",
            "snapshots": [{"status": "scheduled", "args": {"command": scheduled_cmd}},
                          {"status": terminal_status, "args": {"command": terminal_cmd}}]}


def make_run(d, arm="wrapped", exit_code=0, models=None, log=None, recording="default",
             hook_warnings=0, chat_role="main", extra_doc=None, drop_meta_keys=(),
             provenance="live", hooks_registered=2, hook_loading=HOOK_LOADING,
             debug_log="default", archive_cmd=True):
    """A run dir satisfying v5.7 unless a parameter breaks one rule."""
    d = Path(d)
    meta = {"arm": arm, "exit_code": exit_code, "pinned_model": PINNED,
            "utility_models": UTIL, "hook_warnings": hook_warnings, "chat_role": chat_role,
            "hook_loading": hook_loading, "hooks_registered": hooks_registered,
            "provenance": provenance}
    if arm in ("wrapped", "redactonly"):
        meta["live_cmds_dir"] = LIVE_CMDS_DIR
    for k in drop_meta_keys:
        meta.pop(k, None)
    (d / "meta.json").write_text(json.dumps(meta))
    if models is None:
        models = {PINNED: model(roles=["main"])}
    doc = {"response": "ok", "stats": stats(models)}
    if extra_doc:
        doc.update(extra_doc)
    (d / "stdout.json").write_text(json.dumps(doc))
    if debug_log == "default":
        (d / "debug.log").write_text(
            f"[gemini] Hook registry initialized with {hooks_registered} hook entries\n")
    elif debug_log is not None:
        (d / "debug.log").write_text(debug_log)
    if log == "default" or log is None:
        if arm in ("wrapped", "redactonly"):
            log = [{"event": "before", "tool_name": "run_shell_command",
                    "original_command": ORIG, "rewritten": WRAP_CMD},
                   {"event": "after", "tool_name": "run_shell_command",
                    "tool_input_command": WRAP_CMD, "llmContent": "x"}]
        else:
            log = [{"event": "before", "tool_name": "run_shell_command",
                    "original_command": ORIG, "rewritten": "identity"},
                   {"event": "after", "tool_name": "run_shell_command",
                    "tool_input_command": ORIG, "llmContent": "x"}]
    (d / "hook-log.jsonl").write_text("\n".join(json.dumps(e) for e in log) + "\n")
    # v5.7: the archived cmd file lives INSIDE the run dir at cmds/<basename>
    if archive_cmd and arm in ("wrapped", "redactonly"):
        (d / "cmds").mkdir(exist_ok=True)
        (d / "cmds" / "cmd-0001-1.sh").write_text(ORIG, encoding="utf-8")
    if recording == "default":
        if arm in ("wrapped", "redactonly"):
            recording = {"tool_calls": [shell_group("0", ORIG, WRAP_CMD)]}
        else:
            recording = {"tool_calls": [shell_group("0", ORIG, ORIG)]}
    if recording is not None:
        (d / "recording.json").write_text(json.dumps(recording))


class TestValidRuns(unittest.TestCase):
    def test_valid_wrapped_run(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, models={PINNED: model(roles=["main"]), UTIL[0]: model(roles=["classifier"])},
                     chat_role="main")
            v = validate(d)
            self.assertTrue(v["valid"], v["reasons"])
            self.assertTrue(v["cost_eligible"])
            self.assertEqual(v["cmd_file_binding"], "ok")
            self.assertEqual(v["aftertool_semantics"], "mutated")

    def test_valid_raw_run(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, arm="raw")
            v = validate(d)
            self.assertTrue(v["valid"], v["reasons"])
            self.assertTrue(v["cost_eligible"])
            self.assertEqual(v["aftertool_semantics"], "n/a (no rewrite)")

    def test_error_run_valid_but_not_cost_eligible(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, models={PINNED: model(err=2, roles=["main"])})
            v = validate(d)
            self.assertTrue(v["valid"], v["reasons"])
            self.assertFalse(v["cost_eligible"])
            self.assertEqual(v["total_errors"], 2)

    def test_error_key_null_is_fine(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, extra_doc={"error": None})
            v = validate(d)
            self.assertTrue(v["valid"], v["reasons"])


class TestProtocolV57RequiredEvidence(unittest.TestCase):
    """Positive/negative coverage of the fields v5.4-v5.7 made mandatory."""

    def test_missing_hook_loading_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, drop_meta_keys=("hook_loading",))
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("hook_loading" in r for r in v["reasons"]))

    def test_missing_provenance_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, drop_meta_keys=("provenance",))
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("provenance" in r for r in v["reasons"]))

    def test_mock_provenance_valid_but_never_cost_eligible(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, provenance="mock")
            v = validate(d)
            self.assertTrue(v["valid"], v["reasons"])
            self.assertFalse(v["cost_eligible"])
            self.assertEqual(v["provenance"], "mock")
            self.assertTrue(any("synthetic" in n for n in v["notes"]))

    def test_hooks_registered_wrong_count_invalid(self):
        # the silent hook-load failure of 2026-11-29: registry count must be exactly 2
        with tempfile.TemporaryDirectory() as d:
            make_run(d, hooks_registered=1)
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("hooks_registered" in r for r in v["reasons"]))

    def test_debug_log_missing_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, debug_log=None)
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("debug.log required" in r for r in v["reasons"]))

    def test_debug_log_registry_count_mismatch_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, hooks_registered=2,
                     debug_log="[gemini] Hook registry initialized with 1 hook entries\n")
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("registry count" in r for r in v["reasons"]))

    def test_live_provenance_with_loopback_in_debug_log_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, debug_log="Hook registry initialized with 2 hook entries\n"
                                  "connecting to http://127.0.0.1:8080\n")
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("loopback" in r for r in v["reasons"]))

    def test_live_provenance_with_mock_token_signature_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            # req=3, prompt=15=5*3, candidates=3=1*3: the mock server's fixed signature
            m = model(req=3, roles=["main"])
            m["tokens"]["prompt"] = 15
            m["tokens"]["candidates"] = 3
            make_run(d, models={PINNED: m})
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("mock signature" in r for r in v["reasons"]))


class TestMissingOrAmbiguousEvidence(unittest.TestCase):
    def test_no_recording_invalid(self):  # finding 1
        with tempfile.TemporaryDirectory() as d:
            make_run(d, recording=None)
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertFalse(v["cost_eligible"])
            self.assertTrue(any("recording absent" in r for r in v["reasons"]))

    def test_zero_shell_calls_invalid_both_arms(self):  # finding 2
        for arm in ("wrapped", "raw"):
            with tempfile.TemporaryDirectory() as d:
                make_run(d, arm=arm, log=[], recording={"tool_calls": []})
                v = validate(d)
                self.assertFalse(v["valid"], arm)
                self.assertTrue(any("zero shell calls" in r for r in v["reasons"]), arm)

    def test_missing_hook_warnings_key_invalid(self):  # finding 3
        with tempfile.TemporaryDirectory() as d:
            make_run(d, drop_meta_keys=("hook_warnings",))
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("hook_warnings" in r for r in v["reasons"]))

    def test_missing_api_fields_invalid(self):  # finding 4
        with tempfile.TemporaryDirectory() as d:
            m = model()
            del m["api"]
            make_run(d, models={PINNED: m})
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertFalse(v["cost_eligible"])

    def test_top_level_error_object_invalid(self):  # finding 4
        with tempfile.TemporaryDirectory() as d:
            make_run(d, extra_doc={"error": {"type": "RateLimitError", "message": "429"}})
            v = validate(d)
            self.assertFalse(v["valid"])

    def test_top_level_warnings_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, extra_doc={"warnings": ["hook exited with code 1"]})
            v = validate(d)
            self.assertFalse(v["valid"])

    def test_zero_requests_or_tokens_not_cost_eligible(self):  # finding 8
        with tempfile.TemporaryDirectory() as d:
            make_run(d, models={PINNED: model(req=0, tokens_total=0, roles=["main"])})
            v = validate(d)
            self.assertFalse(v["cost_eligible"])


class TestExecutedEvidence(unittest.TestCase):
    def test_wrapped_executed_non_wrapper_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, recording={"tool_calls": [shell_group("0", ORIG, "pytest -q")]})
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("EXECUTED non-wrapper" in r for r in v["reasons"]))

    def test_raw_executed_wrapper_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, arm="raw", recording={"tool_calls": [shell_group("0", ORIG, WRAP_CMD)]})
            v = validate(d)
            self.assertFalse(v["valid"])

    def test_archived_cmd_file_missing_invalid(self):  # finding 6, v5.7 form
        # logged path sits in the run's live cmds dir but the run dir's archive lacks it
        with tempfile.TemporaryDirectory() as d:
            make_run(d, archive_cmd=False)
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("archived cmd file missing" in r for r in v["reasons"]))

    def test_logged_cmd_path_outside_live_dir_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, log=[
                {"event": "before", "tool_name": "run_shell_command",
                 "original_command": ORIG,
                 "rewritten": "hookbrake wrap --cmd-file '/tmp/elsewhere/cmd-0009-1.sh'"},
                {"event": "after", "tool_name": "run_shell_command",
                 "tool_input_command": "x", "llmContent": "x"}])
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("outside the run's live cmds dir" in r for r in v["reasons"]))

    def test_cmd_file_bytes_mismatch_invalid(self):  # finding 6
        with tempfile.TemporaryDirectory() as d:
            make_run(d)
            (Path(d) / "cmds" / "cmd-0001-1.sh").write_text("DIFFERENT CONTENT", encoding="utf-8")
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("bytes differ" in r for r in v["reasons"]))

    def test_aftertool_original_semantics_conflicts_with_mutated_mode(self):
        # aftertool observed pre-rewrite while the recording executed the wrapper:
        # ambiguous evidence, invalid. (v5.7: there is no original-mode revalidation.)
        with tempfile.TemporaryDirectory() as d:
            make_run(d, log=[
                {"event": "before", "tool_name": "run_shell_command",
                 "original_command": ORIG, "rewritten": WRAP_CMD},
                {"event": "after", "tool_name": "run_shell_command",
                 "tool_input_command": ORIG, "llmContent": "x"}],
                recording={"tool_calls": [shell_group("0", ORIG, ORIG)]})
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertFalse(v["cost_eligible"])
            self.assertEqual(v["aftertool_semantics"], "original")

    def test_original_semantics_fail_closed_no_g2_escape(self):
        # v5.3-v5.5 had an "original mode" revalidated with g2_args_capture evidence.
        # v5.7 removed it: original aftertool semantics fail closed, g2 key or not.
        with tempfile.TemporaryDirectory() as d:
            make_run(d, log=[
                {"event": "before", "tool_name": "run_shell_command",
                 "original_command": ORIG, "rewritten": WRAP_CMD},
                {"event": "after", "tool_name": "run_shell_command",
                 "tool_input_command": ORIG, "llmContent": "x"}])
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("tool_input_command != terminal" in r or
                                "EXECUTED non-wrapper" in r for r in v["reasons"]))

    def test_terminal_recording_arbitrary_command_invalid(self):
        # reviewer's "rm -rf /" case: the executed (terminal) command is bound to the
        # wrapper form byte-for-byte in the wrapped arm, not accepted as anything non-wrapper.
        with tempfile.TemporaryDirectory() as d:
            make_run(d, recording={"tool_calls": [shell_group("0", ORIG, "rm -rf /")]})
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("EXECUTED non-wrapper" in r for r in v["reasons"]))

    def test_unknown_semantics_invalid_fail_closed(self):
        # an after entry without tool_input_command cannot be bound to the executed
        # command: invalid under v5.7 (was "valid but not cost-eligible" pre-v5.7)
        with tempfile.TemporaryDirectory() as d:
            make_run(d, log=[
                {"event": "before", "tool_name": "run_shell_command",
                 "original_command": ORIG, "rewritten": WRAP_CMD},
                {"event": "after", "tool_name": "run_shell_command", "llmContent": "x"}])
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertFalse(v["cost_eligible"])
            self.assertTrue(any("lacks tool_input_command" in r for r in v["reasons"]))

    def test_arm_missing_or_misspelled_invalid(self):
        for arm in ("wrap", None):
            with tempfile.TemporaryDirectory() as d:
                make_run(d, arm=arm)
                v = validate(d)
                self.assertFalse(v["valid"], arm)
                self.assertFalse(v["cost_eligible"], arm)

    def test_pinned_model_empty_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, drop_meta_keys=("pinned_model",))
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("pinned_model" in r for r in v["reasons"]))

    def test_chat_role_missing_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, chat_role=None)
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("chat_role" in r for r in v["reasons"]))

    def test_aftertool_mixed_semantics_invalid(self):  # finding 5
        with tempfile.TemporaryDirectory() as d:
            cmd_file2 = f"{LIVE_CMDS_DIR}/cmd-0002-1.sh"
            wrap2 = f"hookbrake wrap --cmd-file '{cmd_file2}'"
            make_run(d, log=[
                {"event": "before", "tool_name": "run_shell_command",
                 "original_command": ORIG, "rewritten": WRAP_CMD},
                {"event": "before", "tool_name": "run_shell_command",
                 "original_command": "ls", "rewritten": wrap2},
                {"event": "after", "tool_name": "run_shell_command",
                 "tool_input_command": WRAP_CMD, "llmContent": "x"},
                {"event": "after", "tool_name": "run_shell_command",
                 "tool_input_command": "ls", "llmContent": "x"}],
                recording={"tool_calls": [shell_group("0", ORIG, WRAP_CMD),
                                          shell_group("1", "ls", wrap2)]})
            (Path(d) / "cmds" / "cmd-0002-1.sh").write_text("ls", encoding="utf-8")
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("mixed pre/post" in r for r in v["reasons"]))


class TestRobustness(unittest.TestCase):
    def test_unparseable_hook_log_is_invalid_not_traceback(self):  # finding 7
        with tempfile.TemporaryDirectory() as d:
            make_run(d)
            (Path(d) / "hook-log.jsonl").write_text("{not json\n")
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("parse error" in r for r in v["reasons"]))

    def test_missing_meta_is_invalid_not_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "stdout.json").write_text("{}")
            v = validate(d)
            self.assertFalse(v["valid"])

    def test_recording_count_mismatch_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, recording={"tool_calls": []})
            v = validate(d)
            self.assertFalse(v["valid"])

    def test_duplicate_tool_call_id_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, recording={"tool_calls": [shell_group("0", ORIG, WRAP_CMD),
                                                  shell_group("0", ORIG, WRAP_CMD)]})
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("duplicate tool_call_id" in r for r in v["reasons"]))

    def test_terminal_before_scheduled_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            g = shell_group("0", ORIG, WRAP_CMD)
            g["snapshots"] = [g["snapshots"][1], g["snapshots"][0]]
            make_run(d, recording={"tool_calls": [g]})
            v = validate(d)
            self.assertFalse(v["valid"])

    def test_terminal_status_not_success_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, recording={"tool_calls": [shell_group("0", ORIG, WRAP_CMD, "error")]})
            v = validate(d)
            self.assertFalse(v["valid"])
            self.assertTrue(any("terminal status" in r for r in v["reasons"]))

    def test_undeclared_model_invalidates(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, models={PINNED: model(), "gemini-3-pro": model()})
            self.assertFalse(validate(d)["valid"])

    def test_chat_role_on_wrong_model_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, models={PINNED: model(roles=["utility"]), UTIL[0]: model(roles=["main"])},
                     chat_role="main")
            self.assertFalse(validate(d)["valid"])

    def test_before_after_mismatch_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, log=[{"event": "before", "tool_name": "run_shell_command",
                              "original_command": ORIG, "rewritten": WRAP_CMD}])
            self.assertFalse(validate(d)["valid"])

    def test_after_entries_filtered_to_shell(self):
        with tempfile.TemporaryDirectory() as d:
            make_run(d, log=[
                {"event": "before", "tool_name": "run_shell_command",
                 "original_command": ORIG, "rewritten": WRAP_CMD},
                {"event": "after", "tool_name": "run_shell_command",
                 "tool_input_command": WRAP_CMD, "llmContent": "x"},
                {"event": "after", "tool_name": "read_file", "llmContent": "y"},
            ])
            v = validate(d)
            self.assertTrue(v["valid"], v["reasons"])


if __name__ == "__main__":
    unittest.main()
