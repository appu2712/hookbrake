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

    def test_redacts_db_urls_jwt_and_hf_tokens(self):
        dsn = "postgres://admin:SuperSecret99@db.internal:5432/prod"
        redis_dsn = "redis://:RedisSecret123@cache.internal:6379/0"
        hf_tok = "hf_" + "aBcDeFgHiJkLmNoPqRsTuVwXyZ123456"
        jwt_tok = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        sample = f"{dsn}\n{redis_dsn}\n{hf_tok}\n{jwt_tok}"

        res = redact_secrets(sample)
        self.assertEqual(res.count, 4)
        self.assertNotIn("SuperSecret99", res.text)
        self.assertNotIn("RedisSecret123", res.text)
        self.assertNotIn(hf_tok, res.text)
        self.assertNotIn(jwt_tok, res.text)
        self.assertIn("postgres://admin:<REDACTED:DB_URL_PASSWORD:", res.text)
        self.assertIn("@db.internal:5432/prod", res.text)

    def test_redacts_enterprise_tokens_and_avoids_false_positives(self):
        secrets = "\n".join([
            "ASIA" + "IOSFODNN7EXAMPLE",
            "AWS_SECRET_ACCESS_KEY=" + "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            "https://hooks.slack.com/" + "services/T0123456789/B0123456789/abcdefghijklmnopqrstuvwx",
            "SG." + "1234567890abcdefghijkl.mnopqrstuvwxyz0123456789ABCDEFGHIJKLMNO",
            "npm_" + "1234567890abcdefghijklmnopqrstuvwxyz",
            "dckr_pat_" + "1234567890abcdefghijklmnopqrstuvwxyz",
            "vcp_" + "1234567890abcdefghijklmnopqrstuvwxyz",
            "sbp_" + "1234567890abcdef1234567890abcdef12345678",
            "ya29." + "a0AfH6SMBx1234567890abcdefghijklmnopqrstuvwxyz",
            "whsec_" + "1234567890abcdefghijklmnopqrstuvwxyz",
            "Authorization: Basic " + "dXNlcjpnaHBfMTIzNDU2Nzg5MGFiY2RlZmdoaWprbG1ub3BxcnN0dXZ3eHl6QUI=",
            "Authorization: Bearer " + "tok_1234567890abcdef",
            "postgres://user:p@ssword123" + "@db.example.com:5432/prod",
        ])
        res = redact_secrets(secrets)
        self.assertEqual(res.count, 13)
        self.assertNotIn("p@ssword123", res.text)
        self.assertNotIn("@ssword123", res.text)

        safe_prose = "\n".join([
            "Use Bearer authentication_protocol_specification for OAuth2 flows.",
            "const hf_datasetTokenizerCacheDirectory = 1;",
            "const r8_modelInferencePipelineV2 = 1;",
            "const sk-migration-script-for-billing-v2 = 1;",
            "pk_live_51H8abcdef1234567890",
        ])
        fp_res = redact_secrets(safe_prose)
        self.assertEqual(fp_res.count, 0, f"Unexpected false positives: {fp_res.types_found}")

    def test_compacts_middle_failures_across_pytest_and_go_test(self):
        # Pytest verbose [xx%] + quiet dots with middle failure
        pytest_mid = (
            ["=== test session starts ==="]
            + [f"tests/test_mod.py::test_{i} PASSED [{i}%]" for i in range(1, 100)]
            + ["FAILED tests/test_mod.py::test_mid - AssertionError: PY_MID_FAIL"]
            + [f"tests/test_mod.py::test_{i} PASSED [99%]" for i in range(101, 220)]
            + ["1 failed, 218 passed in 1.2s"]
        )
        res_py = compact_output("\n".join(pytest_mid), threshold_chars=2500)
        self.assertTrue(res_py.was_compacted)
        self.assertIn("PY_MID_FAIL", res_py.text)

        # Go test verbose with 150 realistic tests and failure at idx 55
        go_lines = []
        for i in range(150):
            name = f"TestBillingServiceIdempotency_ScenarioCase_{i:03d}"
            go_lines.append(f"=== RUN   {name}")
            if i == 55:
                go_lines.append(f"    billing_test.go:42: AssertionError: expected ok")
                go_lines.append(f"--- FAIL: {name} (0.01s)")
            else:
                go_lines.append(f"--- PASS: {name} (0.00s)")
        go_lines.append("FAIL\texample.com/billing\t1.5s")
        res_go = compact_output("\n".join(go_lines), threshold_chars=2500)
        self.assertTrue(res_go.was_compacted)
        self.assertIn("TestBillingServiceIdempotency_ScenarioCase_055", res_go.text)
        self.assertNotIn("ScenarioCase_010", res_go.text)

    def test_compacts_unittest_verbose_passing_lines_preserving_failures(self):
        ok_lines = "\n".join(f"test_case_{i} (tests.test_mod.TestMod.test_case_{i}) ... ok" for i in range(100))
        full = ok_lines + "\nFAIL: test_critical\nAssertionError: broken\nRan 101 tests in 0.2s\n"
        res = compact_output(full, threshold_chars=500)
        self.assertTrue(res.was_compacted)
        self.assertIn("test_output", res.strategy)
        self.assertIn("AssertionError: broken", res.text)
        self.assertNotIn("test_case_50", res.text)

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
