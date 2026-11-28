import tempfile
import unittest
from pathlib import Path

from hookbrake.config import HookBrakeConfig
from hookbrake.doctor import run_doctor


class TestDoctorNote(unittest.TestCase):
    def _row(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            (home / ".claude" / "settings.json").write_text(text, encoding="utf-8")
            return [r for r in run_doctor(home, HookBrakeConfig()) if r["check"] == "claude hook"][0]

    def test_not_installed_note_does_not_claim_a_mention(self):
        row = self._row("{}")
        self.assertEqual(row["status"], "not installed")
        self.assertNotIn("mentions hookbrake", row["detail"])

    def test_present_note_keeps_unverified_wording(self):
        row = self._row('{"hooks": "hookbrake hook"}')
        self.assertEqual(row["status"], "hook entry present")
        self.assertIn("did not run the tool", row["detail"])
