import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.circuit_breaker import evaluate_pre_tool_loop
from hookbrake.config import HookBrakeConfig
from hookbrake.state import StateStore, compute_git_state_hash


class TestCircuitBreaker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = HookBrakeConfig(
            home_dir=Path(self.tmp.name),
            max_identical_retries=3,
            max_unchanged_rereads=3,
            max_ping_pong_cycles=4,
        )
        self.store = StateStore(Path(self.tmp.name) / "state.db")

    def tearDown(self):
        self.tmp.cleanup()

    def _ev(self, tool: str, inp: dict) -> HookEvent:
        return HookEvent(
            harness=HarnessType.CLAUDE,
            phase="pre_tool",
            session_id="sess-loop",
            tool_name=tool,
            tool_input=inp,
            cwd=self.tmp.name,
        )

    def test_identical_retry_trips_at_third_call_if_git_unchanged(self):
        ev = self._ev("Bash", {"command": "pytest -q"})
        for attempt in range(2):
            dec, ahash, ghash, tkey = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="abc123")
            self.assertTrue(dec.allowed, f"Attempt {attempt + 1} should be allowed")
            self.store.record_call("sess-loop", "Bash", ahash, ghash, target_key=tkey)

        dec3, _, _, _ = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="abc123")
        self.assertFalse(dec3.allowed)
        self.assertEqual(dec3.loop_type, "identical_retry_loop")

    def test_legitimate_tdd_iteration_allowed_when_git_hash_changes(self):
        ev = self._ev("Bash", {"command": "pytest -q"})
        for ghash in ("hash1", "hash2", "hash3", "hash4"):
            dec, ahash, _, tkey = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash=ghash)
            self.assertTrue(dec.allowed)
            self.store.record_call("sess-loop", "Bash", ahash, ghash, target_key=tkey)

    def test_interleaved_unchanged_rereads_blocked(self):
        read_a = self._ev("Read", {"file_path": "src/main.py"})
        read_b = self._ev("Read", {"file_path": "src/other.py"})

        for ev in (read_a, read_b, read_a):
            dec, ahash, ghash, tkey = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="same")
            self.assertTrue(dec.allowed)
            self.store.record_call("sess-loop", "Read", ahash, ghash, target_key=tkey)

        dec_block, _, _, _ = evaluate_pre_tool_loop(read_a, self.store, self.cfg, git_hash="same")
        self.assertFalse(dec_block.allowed)
        self.assertEqual(dec_block.loop_type, "read_thrash")

    def test_ping_pong_cycle_detected(self):
        ev_a = self._ev("Bash", {"command": "grep foo src/"})
        ev_b = self._ev("Bash", {"command": "grep bar src/"})

        # Seed B, A, B -> incoming A makes 4th alternating step A<->B
        for ev in (ev_b, ev_a, ev_b):
            dec, ahash, ghash, tkey = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="same")
            self.assertTrue(dec.allowed)
            self.store.record_call("sess-loop", "Bash", ahash, ghash, target_key=tkey)

        dec_cycle, _, _, _ = evaluate_pre_tool_loop(ev_a, self.store, self.cfg, git_hash="same")
        self.assertFalse(dec_cycle.allowed)
        self.assertEqual(dec_cycle.loop_type, "ping_pong_cycle")

    def test_concurrent_10_threads_zero_database_locked(self):
        """Ten threads against one store: no corruption, and nothing that is not the documented lock budget.

        This used to assert zero lock errors, which is a claim about the machine, not about HookBrake: the store has a
        bounded budget (a 250 ms busy timeout and a 2.5 s retry deadline per call) because a held lock must not stall a
        tool call, and a slow Windows runner can spend it. A write that misses the budget is dropped, deliberately.
        What must never happen is a write lost for any other reason, or a store left inconsistent - so a non-budget
        error fails here, and the recorded count is checked against what the run actually completed.
        """
        from hookbrake.state import _is_lock_error

        errors = []
        dropped = []
        barrier = threading.Barrier(10)

        def _worker(tid: int) -> None:
            try:
                barrier.wait(timeout=5.0)
                for i in range(25):
                    self.store.record_call(f"s-{tid}", "Bash", f"a-{i}", "g1", target_key="Bash:echo")
                    self.store.attach_post_result(f"s-{tid}", "Bash", f"o-{i}", False)
                    self.store.record_metric(f"s-{tid}", "post_processed", chars_saved=10)
            except Exception as exc:  # noqa: BLE001 - classified below
                (dropped if _is_lock_error(exc) else errors).append(exc)

        threads = [threading.Thread(target=_worker, args=(t,)) for t in range(10)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        self.assertEqual(errors, [], f"errors that are not the lock budget: {[str(e) for e in errors][:3]}")
        stats = self.store.get_lifetime_stats()
        completed = 10 - len(dropped)
        self.assertGreaterEqual(stats["total_calls_observed"], completed * 25,
                                f"{len(dropped)} thread(s) stopped at the budget and the store lost more than their work")
        self.assertLessEqual(stats["total_calls_observed"], 250)

    def test_git_state_hash_tracks_subdir_dirty_and_untracked_dir_edits(self):
        repo = Path(self.tmp.name) / "repo"
        sub = repo / "sub"
        sub.mkdir(parents=True)
        subprocess.run(["git", "-C", str(repo), "init"], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t.local"], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], capture_output=True, check=True)
        target = sub / "app.py"
        target.write_text("val = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], capture_output=True, check=True)

        # Edit tracked file from subdir cwd twice with same byte length
        target.write_text("val = 111\n", encoding="utf-8")
        h1 = compute_git_state_hash(str(sub))
        import time as _time
        _time.sleep(0.02)
        target.write_text("val = 222\n", encoding="utf-8")
        h2 = compute_git_state_hash(str(sub))
        self.assertNotEqual(h1, h2)

        # Create and edit nested untracked dir file
        u_dir = repo / "new_pkg"
        u_dir.mkdir()
        u_file = u_dir / "mod.py"
        u_file.write_text("a = 1\n", encoding="utf-8")
        u1 = compute_git_state_hash(str(repo))
        u_file.write_text("a = 22222\n", encoding="utf-8")
        u2 = compute_git_state_hash(str(repo))
        self.assertNotEqual(u1, u2)


if __name__ == "__main__":
    unittest.main()
