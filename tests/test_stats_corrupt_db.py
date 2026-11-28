import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hookbrake.cli import main


class TestStatsCorruptDb(unittest.TestCase):
    def _run(self, home, *argv):
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": home, "USERPROFILE": home, "HOOKBRAKE_HOME": str(Path(home) / ".hookbrake")}
        with patch.dict(os.environ, env), redirect_stdout(out), redirect_stderr(err):
            rc = main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_corrupt_state_db_gives_clean_error_and_file_is_unchanged(self):
        with tempfile.TemporaryDirectory() as home:
            db = Path(home) / ".hookbrake" / "state.db"
            db.parent.mkdir(parents=True)
            original = b"this is not a sqlite database" * 50
            db.write_bytes(original)
            for argv in (["stats"], ["stats", "--json"]):
                with self.subTest(argv=argv):
                    rc, out, err = self._run(home, *argv)
                    self.assertEqual(rc, 1)
                    self.assertEqual(out, "")
                    self.assertIn("cannot read state store", err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(db.read_bytes(), original)

    def test_missing_db_still_reports_zeros(self):
        with tempfile.TemporaryDirectory() as home:
            rc, out, _err = self._run(home, "stats")
            self.assertEqual(rc, 0)
            self.assertIn("total_calls_observed", out)


if __name__ == "__main__":
    unittest.main()
