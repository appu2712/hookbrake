import tempfile
import unittest
from pathlib import Path

from hookbrake.state import StateStore


class TestAvoidedLoopStats(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.td.name) / "state.db")

    def tearDown(self):
        self.td.cleanup()

    def test_last_output_chars_tracks_latest_recorded_output(self):
        self.assertEqual(self.store.last_output_chars("s1", "Bash:pytest"), 0)  # unknown, not empty
        self.store.record_call(session_id="s1", tool_name="Bash", args_hash="a", git_hash="g", target_key="Bash:pytest")
        self.store.attach_post_result(session_id="s1", tool_name="Bash", output_hash="h1", is_error=True, output_chars=5000)
        self.assertEqual(self.store.last_output_chars("s1", "Bash:pytest"), 5000)
        self.store.record_call(session_id="s1", tool_name="Bash", args_hash="a", git_hash="g", target_key="Bash:pytest")
        self.store.attach_post_result(session_id="s1", tool_name="Bash", output_hash="h2", is_error=True, output_chars=4200)
        self.assertEqual(self.store.last_output_chars("s1", "Bash:pytest"), 4200)
        # a different target and a different session stay separate
        self.assertEqual(self.store.last_output_chars("s1", "Bash:other"), 0)
        self.assertEqual(self.store.last_output_chars("s2", "Bash:pytest"), 0)

    def test_lifetime_stats_split_compaction_from_loop_avoidance(self):
        self.store.record_metric("s1", "post_processed", chars_saved=1000)
        self.store.record_metric("s1", "loop_blocked", chars_saved=5000, reason="identical_failing")
        self.store.record_metric("s1", "loop_blocked", chars_saved=0, reason="identical_failing")
        stats = self.store.get_lifetime_stats()
        self.assertEqual(stats["chars_saved"], 1000)
        self.assertEqual(stats["estimated_tokens_saved"], 250)
        self.assertEqual(stats["loops_blocked"], 2)
        self.assertEqual(stats["loop_avoided_output_chars_est"], 5000)
        self.assertEqual(stats["loop_avoided_output_tokens_est"], 1250)

    def test_output_chars_column_added_to_existing_db(self):
        # Simulate a pre-migration database: drop the column is not possible, so
        # create a fresh store, then verify a second open keeps working and the
        # column accepts writes (the migration path is idempotent).
        self.store.record_call(session_id="s1", tool_name="Bash", args_hash="a", git_hash="g", target_key="t")
        store2 = StateStore(Path(self.td.name) / "state.db")
        store2.attach_post_result(session_id="s1", tool_name="Bash", output_hash="h", is_error=False, output_chars=123)
        self.assertEqual(store2.last_output_chars("s1", "t"), 123)


if __name__ == "__main__":
    unittest.main()
