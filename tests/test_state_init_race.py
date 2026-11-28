"""Two processes opening the same new state.db at once must both succeed (first-use race in schema setup)."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hookbrake.state import _add_column

SRC = str(Path(__file__).resolve().parents[1] / "src")


class TestAddColumn(unittest.TestCase):
    def test_duplicate_column_is_not_an_error_but_other_errors_are(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE t (a TEXT)")
        _add_column(conn, "ALTER TABLE t ADD COLUMN b TEXT")
        _add_column(conn, "ALTER TABLE t ADD COLUMN b TEXT")  # second call: already there
        with self.assertRaises(sqlite3.OperationalError):
            _add_column(conn, "ALTER TABLE missing ADD COLUMN c TEXT")


@unittest.skipUnless(os.name == "posix", "uses subprocesses and a shell-free wrap")
class TestConcurrentFirstUse(unittest.TestCase):
    def test_parallel_wraps_on_a_fresh_home_all_run(self):
        for _round in range(3):
            with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
                env = {**os.environ, "HOME": home, "PYTHONPATH": SRC}
                procs = [subprocess.Popen([sys.executable, "-m", "hookbrake.cli", "wrap", "--session", "s", "--",
                                           sys.executable, "-c", f"print({i})"], cwd=work, env=env,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(24)]
                results = [p.communicate() + (p.returncode,) for p in procs]
                bad = [r for r in results if r[2] != 0 or "state store" in r[1]]
                self.assertEqual(bad, [], bad[:1])


if __name__ == "__main__":
    unittest.main()
