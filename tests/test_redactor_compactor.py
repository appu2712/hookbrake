import tempfile
import unittest
from pathlib import Path

from hookbrake.compactor import compact_output
from hookbrake.redactor import redact_secrets


class TestRedactorAndCompactor(unittest.TestCase):
    def test_redacts_multiple_secret_types_with_stable_hashes(self):
        aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
        gh_pat = "ghp_" + "a1B2c3D4e5F6g7H8i9J0kLmNoPqRsTuVwXyZ"
        oai_key = "sk-proj-" + "1234567890abcdefABCDEF123456"
        sample = f"AWS={aws_key}\nGH={gh_pat}\nOPENAI={oai_key}\nCOMMIT=95cdd96\n"

        res = redact_secrets(sample)
        self.assertEqual(res.count, 3)
        self.assertNotIn(aws_key, res.text)
        self.assertNotIn(gh_pat, res.text)
        self.assertNotIn(oai_key, res.text)
        self.assertIn("<REDACTED:AWS_ACCESS_KEY:", res.text)
        self.assertIn("COMMIT=95cdd96", res.text)

    def test_compacts_lockfile_diff_while_keeping_code_diff(self):
        code_diff = "diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
        lock_lines = "\n".join(f'+    "pkg-{i}": "1.0.{i}",' for i in range(60))
        lock_diff = f"diff --git a/package-lock.json b/package-lock.json\nindex 1..2 100644\n{lock_lines}\n"
        full = code_diff + lock_diff

        res = compact_output(full, threshold_chars=400)
        self.assertTrue(res.was_compacted)
        self.assertIn("+x = 2", res.text)
        self.assertIn("collapsed", res.text)
        self.assertNotIn('"pkg-55"', res.text)

    def test_compacts_pytest_preserving_failures_and_saving_artifact(self):
        passing = "\n".join(f"tests/test_mod.py::test_case_{i} PASSED" for i in range(150))
        failure = "\n=== FAILURES ===\nAssertionError: expected 200 got 500\n1 failed, 150 passed in 0.4s\n"
        full = "=== test session starts ===\n" + passing + failure

        with tempfile.TemporaryDirectory() as tmp:
            res = compact_output(full, threshold_chars=800, artifacts_dir=Path(tmp))
            self.assertTrue(res.was_compacted)
            self.assertIn("AssertionError: expected 200 got 500", res.text)
            self.assertIsNotNone(res.artifact_path)
            self.assertTrue(res.artifact_path.is_file())
            self.assertEqual(res.artifact_path.read_text(encoding="utf-8"), full)


if __name__ == "__main__":
    unittest.main()
