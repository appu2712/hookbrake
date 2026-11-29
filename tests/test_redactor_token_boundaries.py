import unittest

from hookbrake.redactor import redact_secrets

A = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
SAMPLES = {
    "GITHUB_PAT": "ghp_" + A,
    "AWS_ACCESS_KEY": "AKIAIOSFODNN7EXAMPLE",
    "OPENAI_KEY": "sk-" + A[:30],
    "ANTHROPIC_KEY": "sk-ant-api03-" + A + "xyz",
    "STRIPE_KEY": "sk_live_" + A[:24],
    "NPM_TOKEN": "npm_" + A[:30],
    "SLACK_TOKEN": "xoxb-1234567890-abcdefghijkl",
    "GOOGLE_API_KEY": "AIza" + A[:35],
    "PYPI_TOKEN": "pypi-" + A + A[:10],
}


def red(t, strict=False):
    r = redact_secrets(t, strict=strict)
    return r.text if hasattr(r, "text") else r


class TestTokenBoundaries(unittest.TestCase):
    def test_known_provider_token_is_redacted_when_glued_to_underscore_or_delimiters(self):
        for kind, tok in SAMPLES.items():
            for tmpl in ("tests/test_{t}.py::t", "x/{t}/y.py", "FAILED a_{t}_b.py", "{t}_suffix", "pre_{t}",
                         "a.{t}.b", "--{t}--", "({t})"):
                text = tmpl.format(t=tok)
                with self.subTest(kind=kind, tmpl=tmpl):
                    self.assertNotIn(tok, red(text))

    def test_default_and_strict_modes_agree_on_these(self):
        tok = SAMPLES["GITHUB_PAT"]
        self.assertNotIn(tok, red(f"a_{tok}_b", strict=False))
        self.assertNotIn(tok, red(f"a_{tok}_b", strict=True))

    # controls: behaviour that must NOT change
    def test_letter_or_digit_adjacent_is_still_not_matched(self):
        for kind, tok in SAMPLES.items():
            with self.subTest(kind=kind):
                self.assertIn("x" + tok, red("x" + tok))
                if kind in ("AWS_ACCESS_KEY", "GOOGLE_API_KEY"):  # fixed length; the others just grow
                    self.assertIn(tok + "x", red(tok + "x"))

    def test_ordinary_identifiers_and_paths_unchanged(self):
        for t in ("tests/test_risk_assessment_plan.py::test_ask_for_sk", "sk-short", "task_sk-abc_ghp_short",
                  "AKIA_not_a_key_at_all", "my_npm_token_helper.py", "pypi-short", "test_xoxb_parser.py",
                  "FAILED tests/test_user_manager.py::TestA::test_b[param_1] - assert 1 == 2"):
            with self.subTest(t=t):
                self.assertEqual(red(t), t)

    def test_redaction_is_idempotent(self):
        tok = SAMPLES["GITHUB_PAT"]
        once = red(f"tests/test_{tok}.py")
        self.assertEqual(red(once), once)

    def test_marker_does_not_swallow_neighbours(self):
        out = red("tests/test_" + SAMPLES["AWS_ACCESS_KEY"] + ".py::t")
        self.assertTrue(out.startswith("tests/test_<REDACTED:AWS_ACCESS_KEY:"))
        self.assertTrue(out.endswith(">.py::t"))


if __name__ == "__main__":
    unittest.main()


class TestBoundedCost(unittest.TestCase):
    def test_repeated_hf_and_r8_prefixes_stay_linear(self):
        import time
        for unit in ("hf_", "r8_", "hf_1", "r8_a1", "hf_" + "a" * 19):
            t = unit * (150_000 // len(unit))
            t0 = time.perf_counter()
            red(t)
            red(t, strict=True)
            with self.subTest(unit=unit):
                self.assertLess(time.perf_counter() - t0, 3.0)

    def test_growth_is_not_quadratic(self):
        import time

        def cost(n):
            t = "hf_" * n
            t0 = time.perf_counter()
            red(t)
            return time.perf_counter() - t0
        small, big = cost(10_000), cost(40_000)
        self.assertLess(big, max(small, 0.02) * 12)  # 4x input: linear ~4x, quadratic ~16x

    def test_valid_long_tokens_still_redacted(self):
        hf = "hf_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z"
        r8 = "r8_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z"
        for tok in (hf, r8):
            for tmpl in ("{t}", "tests/test_{t}.py", "k={t}", "a_{t}_b"):
                with self.subTest(tok=tok[:3], tmpl=tmpl):
                    self.assertNotIn(tok, red(tmpl.format(t=tok)))

    def test_digitless_hf_and_one_digit_hf_not_redacted_as_before(self):
        for t in ("hf_" + "abcdefghijklmnopqrstuvwxyz", "hf_" + "abcdefghijklmnopqrst1uvwxyz"):
            self.assertEqual(red(t), t)


class TestNoDigitPrefixFalsePositives(unittest.TestCase):
    def test_snake_case_names_with_npm_vcp_sbp_are_not_redacted(self):
        for p in ("npm", "vcp", "sbp"):
            n = f"get_{p}_" + "abcdefghijklmnopqrstuvwxyz"
            self.assertEqual(red(n), n)
            self.assertEqual(red(f"class_{p}_" + "abcdefghijklmnopqrst"), f"class_{p}_" + "abcdefghijklmnopqrst")

    def test_real_shaped_tokens_with_digits_are_redacted_after_underscore(self):
        for p in ("npm", "vcp", "sbp"):
            tok = f"{p}_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1"
            self.assertNotIn(tok, red(f"tests/test_{tok}.py"))
            self.assertNotIn(tok, red(tok))
