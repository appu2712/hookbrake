"""Retry limit depends on the observed outcome: verified success, failure, or unknown."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.circuit_breaker import SUCCESS_REPEAT_LIMIT, evaluate_pre_tool_loop
from hookbrake.config import HookBrakeConfig
from hookbrake.state import StateStore
from hookbrake.wrapper import run_wrapped_command


def _ev(cmd="pytest -q"):
    return HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="o", tool_name="Bash",
                     tool_input={"command": cmd}, cwd=".")


class OutcomeSemantics(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self._tmp.name) / "s.db")
        self.cfg = HookBrakeConfig()

    def tearDown(self):
        self._tmp.cleanup()

    def run_calls(self, n, outcome):
        """Run n identical calls in an unchanged tree. Return the 1-based call number first blocked, or None."""
        ev = _ev()
        for i in range(1, n + 1):
            dec, ah, gh, tk = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="g")
            if not dec.allowed:
                return i
            self.store.record_call("o", "Bash", ah, gh, target_key=tk)
            if outcome is None:
                continue  # no post phase: the outcome stays unknown
            self.store.attach_post_result("o", "Bash", "x", is_error=(outcome == "failure"), git_hash="g", outcome=outcome)
        return None

    def test_known_failure_keeps_limit_of_three(self):
        self.assertEqual(self.run_calls(6, "failure"), 3)

    def test_unknown_outcome_keeps_limit_of_three(self):
        self.assertEqual(self.run_calls(6, None), 3)

    def test_hook_result_with_no_error_counts_as_success(self):
        # The hook path has no exit status, but PostToolUse does report whether the tool errored. A call whose post
        # result reported no error is a success, so running the same passing command again is not a retry loop.
        #
        # Fixture corrected, assertion untouched: the adapter now turns that reported flag into outcome="success"
        # (adapters._extract_streams), so a fixture that recorded only is_error=False was not carrying what a real
        # envelope carries. The breaker reads the outcome, not the boolean (finding B4).
        ev = _ev()
        for _ in range(4):
            dec, ah, gh, tk = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="g")
            self.assertTrue(dec.allowed)
            self.store.record_call("o", "Bash", ah, gh, target_key=tk)
            self.store.attach_post_result("o", "Bash", "x", is_error=False, git_hash="g", outcome="success")

    def test_a_call_without_a_post_result_stays_unknown(self):
        # No post phase at all: nothing was observed, so repeats still count against the limit of three.
        self.assertEqual(self.run_calls(6, None), 3)

    def test_known_success_repeats_get_higher_limit(self):
        self.assertEqual(self.run_calls(SUCCESS_REPEAT_LIMIT + 3, "success"), SUCCESS_REPEAT_LIMIT)

    def seq(self, outcomes):
        """Feed outcomes (success/failure/None) as consecutive identical calls; return the allowed flag before each."""
        ev = _ev()
        allowed = []
        self.n = getattr(self, "n", 0) + 1
        self.store = StateStore(Path(self._tmp.name) / f"seq{self.n}.db")
        for outcome in outcomes:
            dec, ah, gh, tk = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="g")
            allowed.append(dec.allowed)
            if not dec.allowed:
                break
            cid = self.store.record_call("o", "Bash", ah, gh, target_key=tk)
            if outcome is None:
                continue  # no post phase: the outcome stays unknown
            self.store.attach_post_result("o", "Bash", "x", outcome == "failure", git_hash="g", outcome=outcome, call_id=cid)
        return allowed

    def test_a_different_failure_output_is_progress_not_a_loop(self):
        # Same command, same failure count, but the output keeps changing: the agent is learning something.
        ev = _ev()
        allowed = []
        for out in ("x", "y", "z", "w"):
            dec, ah, gh, tk = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="g")
            allowed.append(dec.allowed)
            if not dec.allowed:
                break
            cid = self.store.record_call("o", "Bash", ah, gh, target_key=tk)
            self.store.attach_post_result("o", "Bash", out, True, git_hash="g", outcome="failure", call_id=cid)
        self.assertEqual(allowed, [True, True, True, True])

    def test_trailing_success_ends_failure_run(self):
        F, P = "failure", "success"
        self.assertEqual(self.seq([F, F, P]), [True, True, False])       # 3rd call blocked before it can run
        self.assertEqual(self.seq([F, P, P, P]), [True, True, True, True])  # recovery pass allowed, more allowed
        self.assertEqual(self.seq([F, P, F, P, F, P]), [True] * 6)          # flaky alternation not stopped early

    def test_trailing_failures_still_block_after_a_success(self):
        F, P = "failure", "success"
        self.assertEqual(self.seq([P, F, F, P]), [True, True, True, False])
        self.assertEqual(self.seq([P, F, None, P]), [True, True, True, False])

    def test_unknown_counts_with_failures(self):
        self.assertEqual(self.seq([None, "failure", "success"]), [True, True, False])

    def test_success_then_unknown_is_not_blocked_until_second_unproven(self):
        self.assertEqual(self.seq(["success", None, None, "success"]), [True, True, True, False])

    def test_configured_higher_max_is_not_undercut_by_cap(self):
        self.cfg = HookBrakeConfig(max_identical_retries=50)
        self.assertEqual(self.seq(["success"] * 30), [True] * 30)
        self.assertEqual(self.seq(["success"] * 60).index(False) + 1, 50)
        self.assertEqual(self.seq(["failure"] * 60).index(False) + 1, 50)

    def test_configured_lower_max_still_blocks_failures_early(self):
        self.cfg = HookBrakeConfig(max_identical_retries=2)
        self.assertEqual(self.seq(["failure"] * 4).index(False) + 1, 2)

    def test_total_identical_cap_applies_to_mixed_streaks(self):
        pattern = ["failure", "success"] * 12
        allowed = self.seq(pattern)
        self.assertEqual(allowed.index(False) + 1, SUCCESS_REPEAT_LIMIT)

    def test_later_unset_outcome_does_not_overwrite_recorded_one(self):
        ev = _ev()
        dec, ah, gh, tk = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="g")
        self.store.record_call("o", "Bash", ah, gh, target_key=tk)
        self.store.attach_post_result("o", "Bash", "x", False, git_hash="g", outcome="success")
        self.store.attach_post_result("o", "Bash", "y", False)
        self.assertEqual(self.store.recent_calls("o")[-1].outcome, "success")

    def test_old_database_without_outcome_column_migrates(self):
        import sqlite3
        p = Path(self._tmp.name) / "old.db"
        conn = sqlite3.connect(p)  # closed explicitly: Windows locks the file while it is open
        try:
            conn.execute("CREATE TABLE tool_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, ts REAL NOT NULL, "
                         "tool_name TEXT NOT NULL, args_hash TEXT NOT NULL, git_hash TEXT NOT NULL, output_hash TEXT NOT NULL DEFAULT '', "
                         "is_error INTEGER NOT NULL DEFAULT 0, target_key TEXT NOT NULL DEFAULT '')")
            conn.execute("INSERT INTO tool_calls (session_id, ts, tool_name, args_hash, git_hash) VALUES ('o', 1, 'Bash', 'h', 'g')")
            conn.commit()
        finally:
            conn.close()
        store = StateStore(p)
        self.assertEqual(store.recent_calls("o")[0].outcome, "unknown")


class Attribution(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self._tmp.name) / "s.db")

    def tearDown(self):
        self._tmp.cleanup()

    def test_interleaved_calls_get_their_own_outcome_by_id(self):
        a = self.store.record_call("o", "Bash", "hashA", "g", target_key="A")
        b = self.store.record_call("o", "Bash", "hashB", "g", target_key="B")
        self.store.attach_post_result("o", "Bash", "ob", True, git_hash="gb", outcome="failure", call_id=b)
        self.store.attach_post_result("o", "Bash", "oa", False, git_hash="ga", outcome="success", call_id=a)
        rows = {r.args_hash: r for r in self.store.recent_calls("o")}
        self.assertEqual((rows["hashA"].outcome, rows["hashA"].post_git_hash), ("success", "ga"))
        self.assertEqual((rows["hashB"].outcome, rows["hashB"].post_git_hash), ("failure", "gb"))

    def test_identical_concurrent_calls_finish_out_of_order(self):
        first = self.store.record_call("o", "Bash", "same", "g")
        second = self.store.record_call("o", "Bash", "same", "g")
        self.store.attach_post_result("o", "Bash", "x", True, git_hash="g2", outcome="failure", call_id=second)
        self.store.attach_post_result("o", "Bash", "x", False, git_hash="g1", outcome="success", call_id=first)
        r = self.store.recent_calls("o")
        self.assertEqual([x.outcome for x in r], ["success", "failure"])

    def test_call_id_from_another_session_is_ignored(self):
        other = self.store.record_call("other", "Bash", "h", "g")
        mine = self.store.record_call("o", "Bash", "h", "g")
        self.store.attach_post_result("o", "Bash", "x", False, outcome="success", call_id=other)
        self.assertEqual(self.store.recent_calls("other")[0].outcome, "unknown")
        self.assertEqual(self.store.recent_calls("o")[0].outcome, "unknown")
        self.assertIsNotNone(mine)

    def test_threads_attach_exact_rows(self):
        import threading
        results = {}

        def work(i):
            cid = self.store.record_call("o", "Bash", "same", "g")
            outcome = "success" if i % 2 else "failure"
            self.store.attach_post_result("o", "Bash", "x", i % 2 == 0, git_hash=f"p{i}", outcome=outcome, call_id=cid)
            results[cid] = (outcome, f"p{i}")

        ts = [threading.Thread(target=work, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(results), 8)
        rows = self.store.recent_calls("o", limit=20)
        self.assertEqual(sorted((r.outcome, r.post_git_hash) for r in rows), sorted(results.values()))

    def test_hook_path_without_id_prefers_matching_args(self):
        self.store.record_call("o", "Bash", "hashA", "g")
        self.store.record_call("o", "Bash", "hashB", "g")
        self.store.attach_post_result("o", "Bash", "x", False, git_hash="pa", args_hash="hashA")
        rows = {r.args_hash: r for r in self.store.recent_calls("o")}
        self.assertEqual(rows["hashA"].post_git_hash, "pa")
        self.assertEqual(rows["hashB"].post_git_hash, "")


class WrapEndToEnd(unittest.TestCase):
    def run_wrap(self, argv, n, session):
        codes = []
        with tempfile.TemporaryDirectory() as t:
            repo = Path(t) / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, capture_output=True)
            cfg = HookBrakeConfig(home_dir=Path(t) / "home")
            # A dict with no HOOKBRAKE_DB in it removes the variable for the block and puts the old value back on the
            # way out; popping and restoring by hand left the variable unset if the body raised before the finally.
            with mock.patch.dict(os.environ, {}):
                os.environ.pop("HOOKBRAKE_DB", None)
                for _ in range(n):
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        codes.append(run_wrapped_command(argv, session_id=session, cwd=str(repo), config=cfg))
        return codes

    def test_passing_command_repeated_is_not_blocked_at_three(self):
        codes = self.run_wrap([sys.executable, "-c", "print('ok')"], 6, "pass")
        self.assertEqual(codes, [0] * 6)

    def test_failing_command_repeated_is_blocked_at_three(self):
        codes = self.run_wrap([sys.executable, "-c", "import sys; sys.exit(1)"], 5, "fail")
        self.assertEqual(codes, [1, 1, 2, 2, 2])


if __name__ == "__main__":
    unittest.main()


class B4Consumer(unittest.TestCase):
    """The consumer the review named: the loop breaker must not read absence-of-error as success."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self._tmp.name) / "s.db")
        self.cfg = HookBrakeConfig()

    def tearDown(self):
        self._tmp.cleanup()

    def test_boolean_without_an_outcome_no_longer_counts_as_a_proven_success(self):
        """Before: is_error=False with a post result was credited as success, so an unobserved call was uncounted."""
        ev = _ev()
        blocked_at = None
        for i in range(1, 7):
            dec, ah, gh, tk = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="g")
            if not dec.allowed:
                blocked_at = i
                break
            self.store.record_call("o", "Bash", ah, gh, target_key=tk)
            # is_error=False but outcome stays unknown: nothing the host reported
            self.store.attach_post_result("o", "Bash", "x", is_error=False, git_hash="g")
        self.assertEqual(blocked_at, 3)
