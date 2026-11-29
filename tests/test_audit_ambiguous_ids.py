"""Outcome linking in the audit: an id that appears on more than one call, or on results that disagree, is ambiguous and
gives unknown (never the first or last result). Unique ids and id-less pairing behave as before."""
import unittest

from hookbrake.audit import _link_outcomes


def call(i):
    return {"kind": "call", "id": i, "name": "c"}


def res(i, status):
    return {"kind": "result", "id": i, "status": status}


def link(events):
    _link_outcomes(events)
    return [e["status"] for e in events if e["kind"] == "call"]


class TestAmbiguousIds(unittest.TestCase):
    def test_unique_interleaved_ids_still_link(self):
        self.assertEqual(link([call("a"), call("b"), call("c"), res("c", "ok"), res("a", "error"), res("b", "ok")]), ["error", "ok", "ok"])

    def test_duplicate_call_ids_are_unknown_not_last_result(self):
        self.assertEqual(link([call("a"), call("a"), res("a", "error"), res("a", "ok")]), ["unknown", "unknown"])

    def test_duplicate_call_ids_with_one_result_are_unknown(self):
        self.assertEqual(link([call("a"), call("a"), res("a", "ok")]), ["unknown", "unknown"])

    def test_duplicate_calls_across_commands_out_of_order(self):
        self.assertEqual(link([call("a"), res("a", "ok"), call("a"), call("b"), res("b", "error"), res("a", "error")]), ["unknown", "unknown", "error"])

    def test_conflicting_results_for_one_call_are_unknown(self):
        self.assertEqual(link([call("a"), res("a", "error"), res("a", "ok")]), ["unknown"])

    def test_agreeing_duplicate_results_for_one_call_keep_status(self):
        self.assertEqual(link([call("a"), res("a", "error"), res("a", "error")]), ["error"])

    def test_ambiguous_id_does_not_affect_other_ids(self):
        self.assertEqual(link([call("a"), call("a"), call("b"), res("a", "ok"), res("b", "error")]), ["unknown", "unknown", "error"])

    def test_idless_pairing_unchanged(self):
        self.assertEqual(link([call(None), call(None), res(None, "error"), res(None, "ok")]), ["error", "ok"])

    def test_idless_does_not_pair_with_ambiguous_id(self):
        self.assertEqual(link([call("a"), call("a"), call(None), res("a", "ok"), res(None, "error")]), ["unknown", "unknown", "error"])

    def test_missing_result_and_orphan_stay_unknown(self):
        self.assertEqual(link([call("a"), call("b"), res("b", "ok"), res("zzz", "error")]), ["unknown", "ok"])


if __name__ == "__main__":
    unittest.main()


class TestUnhashableIds(unittest.TestCase):
    def test_list_and_dict_ids_are_unknown_and_do_not_raise(self):
        self.assertEqual(link([call(["x"]), res(["x"], "ok"), call({"k": 1}), res({"k": 1}, "error")]), ["unknown", "unknown"])

    def test_nested_unhashable_id_is_unknown(self):
        self.assertEqual(link([call(("a", ["b"])), res(("a", ["b"]), "ok")]), ["unknown"])

    def test_valid_ids_still_link_next_to_invalid_ones(self):
        self.assertEqual(link([call("a"), call(["x"]), call("b"), res(["x"], "ok"), res("b", "error"), res("a", "ok")]), ["ok", "unknown", "error"])

    def test_invalid_id_does_not_pair_with_idless(self):
        self.assertEqual(link([call(["x"]), call(None), res(["x"], "error"), res(None, "ok")]), ["unknown", "ok"])

    def test_invalid_result_does_not_shift_idless_pairing(self):
        self.assertEqual(link([call(None), call(None), res({"k": 1}, "error"), res(None, "ok")]), ["ok", "unknown"])

    def test_invalid_id_result_for_valid_call_is_not_matched(self):
        self.assertEqual(link([call("a"), res(["a"], "ok")]), ["unknown"])


class TestAuditContinuesPastBadIds(unittest.TestCase):
    def test_audit_continues_with_unhashable_ids_in_one_file(self):
        import json
        import tempfile
        from pathlib import Path

        from hookbrake.audit import audit_sessions

        def rec(kind, **kw):
            if kind == "use":
                return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}, **kw}]}}
            return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok", "is_error": False, **kw}]}}

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "bad.jsonl").write_text("\n".join(json.dumps(r) for r in (rec("use", id=["x"]), rec("res", tool_use_id=["x"]))) + "\n")
            (root / "good.jsonl").write_text("\n".join(json.dumps(r) for r in (rec("use", id="t1"), rec("res", tool_use_id="t1"))) + "\n")
            report = audit_sessions(agent="claude", target_path=root)
            self.assertEqual(report.sessions_scanned, 2)
