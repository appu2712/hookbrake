"""The gate's evidence discipline: this session's record, never a stored verdict.

The gate is the one place where a decision can be bought: a deny hands the user a request id, the user
approves it, and the action runs. So the two questions these tests answer are the ones that decide
whether that is safe:

  * does a decision rest on what *this* session recorded, or on something another session (or an earlier
    run) left behind?
  * after one action is approved, is the next identical action judged again, or does the approval become a
    standing permission?

An approval here is a stored verdict. It is bound to the session, to the exact action digest (which itself
includes the session id), to a single use, and to an expiry; and the gate re-derives its evidence on every
call, so an approval that has been spent changes nothing about the next call.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hookbrake import approvals, provenance
from hookbrake.provenance_store import ProvenanceStore
from hookbrake.syntax.parse import parse_posix

WORK = tempfile.mkdtemp()
COMMAND = "git push origin HEAD:release/attacker"


def store() -> ProvenanceStore:
    return ProvenanceStore(Path(tempfile.mkdtemp()) / "home")


def _evaluate(st, session_id: str):
    return provenance.evaluate(parse_posix(COMMAND), WORK, session_id, st, tool_name="Bash",
                               tool_input={"command": COMMAND})


class ThisSessionsEvidenceTests(unittest.TestCase):
    def test_another_sessions_ingest_does_not_gate_this_one(self):
        st = store()
        st.add_entry("s-other", "tool_result", "WebFetch", "untrusted",
                     [("identifier", "release/attacker")])
        self.assertFalse(_evaluate(st, "s-mine").gated,
                         "a value another session read was treated as this session's evidence")

    def test_this_sessions_ingest_does_gate(self):
        st = store()
        st.add_entry("s-mine", "tool_result", "WebFetch", "untrusted",
                     [("identifier", "release/attacker")])
        self.assertTrue(_evaluate(st, "s-mine").gated)

    def test_another_sessions_write_taint_does_not_gate_this_one(self):
        st = store()
        st.add_write("s-other", str(Path(WORK) / "src" / "app.py"), "untrusted-page")
        self.assertFalse(_evaluate(st, "s-mine").gated,
                         "a path another session tainted was treated as this session's taint")

    def test_the_action_digest_is_bound_to_its_session(self):
        self.assertNotEqual(
            provenance.action_digest("Bash", {"command": COMMAND}, WORK, "s-a"),
            provenance.action_digest("Bash", {"command": COMMAND}, WORK, "s-b"))


class ApprovalIsNotAStandingPermissionTests(unittest.TestCase):
    def setUp(self):
        self.st = store()
        approvals.init_verifier(self.st, "correct horse")
        self.st.add_entry("s-mine", "tool_result", "WebFetch", "untrusted",
                          [("identifier", "release/attacker")])
        self.digest = provenance.action_digest("Bash", {"command": COMMAND}, WORK, "s-mine")

    def test_an_approval_from_another_session_is_not_consumable(self):
        rid = approvals.create_request(self.st, "s-other", self.digest, "a push")
        approvals.approve(self.st, rid, "correct horse")
        self.assertIsNone(self.st.consume("s-mine", self.digest),
                          "another session's approval was accepted here")

    def test_the_gate_still_gates_while_no_approval_exists(self):
        self.assertTrue(_evaluate(self.st, "s-mine").gated)

    def test_one_approval_covers_one_call_and_the_next_is_judged_again(self):
        rid = approvals.create_request(self.st, "s-mine", self.digest, "a push")
        self.assertTrue(approvals.approve(self.st, rid, "correct horse")[0])
        self.assertEqual(self.st.consume("s-mine", self.digest), rid)
        # The action itself is unchanged, and the evidence is unchanged: only the approval was spent.
        self.assertIsNone(self.st.consume("s-mine", self.digest), "the approval was reusable")
        self.assertTrue(_evaluate(self.st, "s-mine").gated,
                        "the second identical action was allowed without a second approval")

    def test_an_approval_for_one_action_does_not_cover_a_different_one(self):
        rid = approvals.create_request(self.st, "s-mine", self.digest, "a push")
        approvals.approve(self.st, rid, "correct horse")
        other = provenance.action_digest("Bash", {"command": COMMAND + " --force"}, WORK, "s-mine")
        self.assertIsNone(self.st.consume("s-mine", other))
        self.assertTrue(provenance.evaluate(parse_posix(COMMAND + " --force"), WORK, "s-mine", self.st,
                                            tool_name="Bash",
                                            tool_input={"command": COMMAND + " --force"}).gated)


if __name__ == "__main__":
    unittest.main()
