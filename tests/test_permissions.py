import os
import stat
import tempfile
import unittest
from pathlib import Path

from hookbrake.compactor import compact_output
from hookbrake.state import StateStore


@unittest.skipUnless(os.name == "posix", "POSIX permissions only")
class TestPrivatePermissions(unittest.TestCase):
    def test_artifacts_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            art = Path(tmp) / "artifacts"
            old = os.umask(0o022)
            try:
                res = compact_output("x\n" * 5000, threshold_chars=100, artifacts_dir=art)
            finally:
                os.umask(old)
            self.assertIsNotNone(res.artifact_path)
            self.assertEqual(stat.S_IMODE(art.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(res.artifact_path.stat().st_mode), 0o600)

    def test_state_dir_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "hb"
            old = os.umask(0o022)
            try:
                StateStore(d / "state.db")
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o700)


if __name__ == "__main__":
    unittest.main()
