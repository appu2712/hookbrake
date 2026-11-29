import json
import os
import tempfile
import unittest
from pathlib import Path

from hookbrake.config import HookBrakeConfig
from hookbrake.doctor import run_doctor


class TestDoctorInvalidUtf8(unittest.TestCase):
    def test_invalid_utf8_settings_file_is_unknown_and_other_rows_still_reported(self):
        with tempfile.TemporaryDirectory() as home:
            bad = Path(home) / ".claude" / "settings.json"
            bad.parent.mkdir(parents=True)
            original = b'{"m": "\xff\xfe"}'
            bad.write_bytes(original)
            good = Path(home) / ".gemini" / "settings.json"
            good.parent.mkdir(parents=True)
            good.write_text(json.dumps({"hooks": {"x": "hookbrake hook"}}), encoding="utf-8")
            rows = {r["check"]: r for r in run_doctor(Path(home), HookBrakeConfig())}
            self.assertEqual(rows["claude hook"]["status"], "unknown")
            self.assertIn("not valid UTF-8", rows["claude hook"]["detail"])
            self.assertEqual(rows["gemini hook"]["status"], "hook entry present")
            self.assertIn("cursor hook", rows)
            self.assertEqual(bad.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
