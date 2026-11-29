import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

from hookbrake.audit import audit_sessions
from hookbrake.cli import main


def _use(i, usage):
    return {"type": "assistant", "message": {"role": "assistant", "usage": usage, "content": [
        {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": "pytest"}}]}}


def _res(i):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": f"t{i}", "content": "ok\n"}]}}


class TestAuditMalformedUsage(unittest.TestCase):
    def test_malformed_usage_does_not_abort_audit_of_other_files(self):
        bad_values = ["abc", [1], {"a": 1}, float("inf"), 1e400, True, None]
        for bad in bad_values:
            with self.subTest(bad=repr(bad)), tempfile.TemporaryDirectory() as d:
                good = Path(d) / "good.jsonl"
                good.write_text("".join(json.dumps(r) + "\n" for r in (_use(0, {"cache_read_input_tokens": 5}), _res(0))))
                odd = Path(d) / "odd.jsonl"
                odd.write_text("".join(json.dumps(r) + "\n" for r in (_use(0, {"cache_read_input_tokens": bad}), _res(0))))
                report = audit_sessions(target_path=Path(d))
                self.assertEqual(report.sessions_scanned, 2)
                self.assertEqual(report.tool_calls_scanned, 2)



def _turn_log(usages):
    rows = []
    for i, u in enumerate(usages):
        rows += [_use(i, u), _res(i)]
    return "".join(json.dumps(r) + "\n" for r in rows)


class TestAuditUnknownIsNotZero(unittest.TestCase):
    def _audit(self, usages):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "s.jsonl").write_text(_turn_log(usages))
            return audit_sessions(target_path=Path(d))

    def test_malformed_count_does_not_create_false_cache_break(self):
        known = {"cache_read_input_tokens": 10000, "cache_creation_input_tokens": 0}
        # Turn 2 is unreadable; if treated as 0 with a big creation count it would look like a break.
        report = self._audit([known, {"cache_read_input_tokens": "abc", "cache_creation_input_tokens": 5000},
                              {"cache_read_input_tokens": 100, "cache_creation_input_tokens": 5000}])
        self.assertEqual(report.cache_breaks, [])
        self.assertEqual(report.unreadable_usage_turns, 1)

    def test_readable_counts_still_detect_break(self):
        report = self._audit([{"cache_read_input_tokens": 10000, "cache_creation_input_tokens": 0},
                              {"cache_read_input_tokens": 100, "cache_creation_input_tokens": 5000}])
        self.assertEqual(len(report.cache_breaks), 1)
        self.assertEqual(report.unreadable_usage_turns, 0)

    def test_break_after_unreadable_turn_is_found_once_counts_are_known_again(self):
        report = self._audit([{"cache_read_input_tokens": [1]}, {"cache_read_input_tokens": 10000, "cache_creation_input_tokens": 0},
                              {"cache_read_input_tokens": 100, "cache_creation_input_tokens": 5000}])
        self.assertEqual(len(report.cache_breaks), 1)
        self.assertEqual(report.unreadable_usage_turns, 1)


    def test_unreadable_creation_count_skips_that_turn_and_is_reported(self):
        report = self._audit([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0},
                              {"cache_read_input_tokens": 100, "cache_creation_input_tokens": "abc"}])
        self.assertEqual(report.cache_breaks, [])
        self.assertEqual(report.unreadable_usage_turns, 1)
        self.assertIn("unreadable_usage_turns", report.to_dict())


    def test_bad_read_count_also_skips_the_next_turn_comparison(self):
        # A real drop at turn 3 cannot be compared with an unreadable turn 2, so it is not reported.
        report = self._audit([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0},
                              {"cache_read_input_tokens": "abc"},
                              {"cache_read_input_tokens": 60, "cache_creation_input_tokens": 5000}])
        self.assertEqual(report.cache_breaks, [])
        self.assertEqual(report.unreadable_usage_turns, 1)

    def test_bad_create_count_keeps_the_next_turn_comparison(self):
        # The cache-read value of the unreadable turn is known, so the following turn is still compared with it.
        report = self._audit([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": "abc"},
                              {"cache_read_input_tokens": 60, "cache_creation_input_tokens": 5000}])
        self.assertEqual(len(report.cache_breaks), 1)
        self.assertEqual(report.unreadable_usage_turns, 1)

    def test_log_without_tool_calls_still_counts_unreadable_turns(self):
        # No tool calls: the audit falls back to the other log shape; the usage check still ran, so the count stands.
        with tempfile.TemporaryDirectory() as d:
            row = {"type": "assistant", "message": {"role": "assistant", "usage": {"cache_read_input_tokens": "abc"}}}
            (Path(d) / "s.jsonl").write_text(json.dumps(row) + "\n")
            report = audit_sessions(target_path=Path(d))
        self.assertEqual(report.unreadable_usage_turns, 1)

    def test_cli_text_and_json_report_the_skipped_check(self):
        with tempfile.TemporaryDirectory() as d:
            logs = Path(d) / "logs"
            logs.mkdir()
            (logs / "s.jsonl").write_text(_turn_log([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0},
                                                      {"cache_read_input_tokens": "abc"}]))
            env = {"HOME": d, "USERPROFILE": d, "HOOKBRAKE_HOME": str(Path(d) / ".hb")}
            for argv in (["audit", str(logs)], ["audit", str(logs), "--json"]):
                out = io.StringIO()
                with patch.dict(os.environ, env), contextlib.redirect_stdout(out):
                    rc = main(argv)
                self.assertEqual(rc, 0)
                if "--json" in argv:
                    self.assertEqual(json.loads(out.getvalue())["unreadable_usage_turns"], 1)
                else:
                    text = out.getvalue()
                    self.assertIn("Turns with missing or unreadable cache token counts: 1", text)
                    self.assertIn("and for the turn after one whose cache-read count is missing or unreadable", text)
            clean = io.StringIO()
            (logs / "s.jsonl").write_text(_turn_log([{"cache_read_input_tokens": 5, "cache_creation_input_tokens": 0}]))
            with patch.dict(os.environ, env), contextlib.redirect_stdout(clean):
                main(["audit", str(logs)])
            self.assertNotIn("unreadable", clean.getvalue())


    def test_absent_or_null_read_count_is_unknown_not_zero(self):
        full = {"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0}
        for second in ({"cache_creation_input_tokens": 5000},
                       {"cache_read_input_tokens": None, "cache_creation_input_tokens": 5000},
                       {"cache_read_input_tokens": True, "cache_creation_input_tokens": 5000}):
            with self.subTest(second=second):
                report = self._audit([full, second])
                self.assertEqual(report.cache_breaks, [])
                self.assertEqual(report.unreadable_usage_turns, 1)

    def test_absent_create_count_is_unknown_and_next_turn_still_compares(self):
        report = self._audit([{"cache_read_input_tokens": 50000},
                              {"cache_read_input_tokens": 60, "cache_creation_input_tokens": 5000}])
        self.assertEqual(report.unreadable_usage_turns, 1)
        self.assertEqual(len(report.cache_breaks), 1)

    def test_explicit_zero_counts_are_observed_zeros(self):
        report = self._audit([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0},
                              {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 5000}])
        self.assertEqual(len(report.cache_breaks), 1)
        self.assertEqual(report.unreadable_usage_turns, 0)

    def test_turns_without_any_cache_fields_are_counted_and_make_no_finding(self):
        # Documents the cost of not assuming omitted means zero: logs with no cache fields are all counted.
        report = self._audit([{"input_tokens": 3}, {"input_tokens": 4}])
        self.assertEqual(report.cache_breaks, [])
        self.assertEqual(report.unreadable_usage_turns, 2)


    def test_negative_counts_are_unknown_not_a_false_finding(self):
        full = {"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0}
        for second in ({"cache_read_input_tokens": -5, "cache_creation_input_tokens": 5000},
                       {"cache_read_input_tokens": -1.5, "cache_creation_input_tokens": 5000},
                       {"cache_read_input_tokens": -0.5, "cache_creation_input_tokens": 5000},
                       {"cache_read_input_tokens": -0.9, "cache_creation_input_tokens": 5000},
                       {"cache_read_input_tokens": "-0.5", "cache_creation_input_tokens": 5000},
                       {"cache_read_input_tokens": 100, "cache_creation_input_tokens": -0.5},
                       {"cache_read_input_tokens": 100, "cache_creation_input_tokens": -5000}):
            with self.subTest(second=second):
                report = self._audit([full, second])
                self.assertEqual(report.cache_breaks, [])
                self.assertEqual(report.unreadable_usage_turns, 1)

    def test_negative_read_skips_successor_and_zero_stays_valid(self):
        report = self._audit([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0},
                              {"cache_read_input_tokens": -3, "cache_creation_input_tokens": 0},
                              {"cache_read_input_tokens": 60, "cache_creation_input_tokens": 5000}])
        self.assertEqual(report.cache_breaks, [])
        self.assertEqual(report.unreadable_usage_turns, 1)
        control = self._audit([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0},
                               {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 5000}])
        self.assertEqual(len(control.cache_breaks), 1)
        self.assertEqual(control.unreadable_usage_turns, 0)
        for zero in (0, 0.0, -0.0):
            with self.subTest(zero=zero):
                again = self._audit([{"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 0},
                                     {"cache_read_input_tokens": zero, "cache_creation_input_tokens": 5000}])
                self.assertEqual(len(again.cache_breaks), 1)
                self.assertEqual(again.unreadable_usage_turns, 0)


if __name__ == "__main__":
    unittest.main()
