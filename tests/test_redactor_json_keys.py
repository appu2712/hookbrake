import time
import unittest

from hookbrake.redactor import redact_secrets


def strict(text):
    return redact_secrets(text, strict=True).text


class TestQuotedKeyStrict(unittest.TestCase):
    """Strict mode covers secrets printed as quoted key/value pairs (JSON, Python dict reprs). Default mode is unchanged."""

    def test_double_quoted_json(self):
        for key in ("api_key", "password", "access_token", "client_secret", "private_key"):
            with self.subTest(key=key):
                out = strict('{"%s": "synthetic-value-12345"}' % key)
                self.assertNotIn("synthetic-value-12345", out)
                self.assertIn("<REDACTED:GENERIC_ASSIGNMENT:", out)
                self.assertTrue(out.startswith('{"%s": "' % key) and out.endswith('"}'))

    def test_single_quoted_dict_repr_and_no_space(self):
        self.assertNotIn("synthetic-value-12345", strict("{'secret': 'synthetic-value-12345'}"))
        self.assertNotIn("synthetic-value-12345", strict('{"password":"synthetic-value-12345","user":"bob"}'))
        self.assertIn('"user":"bob"', strict('{"password":"synthetic-value-12345","user":"bob"}'))

    def test_escaped_quote_inside_value_does_not_leave_a_tail(self):
        out = strict('{"password":"abcd\\"efghijkl-synthetic"}')
        self.assertNotIn("efghijkl", out)
        self.assertNotIn("abcd", out)

    def test_value_with_spaces_inside_quotes(self):
        self.assertNotIn("pa ss word", strict('{"password": "pa ss word value"}'))

    def test_nested_object(self):
        self.assertNotIn("synthetic-value-12345", strict('{"a":{"client_secret":"synthetic-value-12345"}}'))

    def test_default_mode_is_unchanged(self):
        for text in ('{"api_key": "synthetic-value-12345"}', "{'secret': 'synthetic-value-12345'}"):
            self.assertEqual(redact_secrets(text).text, text)

    def test_settings_that_are_not_secrets_stay_readable(self):
        for text in ('{"token_count": 12345678}', '{"secret_name": "my-prod-secret-name"}',
                     '{"api_key_file": "/etc/keys/api.txt"}', '{"tokens": "abcdefgh12345"}'):
            with self.subTest(text=text):
                self.assertEqual(strict(text), text)

    def test_placeholders_short_values_and_non_strings(self):
        for text in ('{"api_key": "${API_KEY_VALUE}"}', '{"api_key": "<your-key-here>"}',
                     '{"password":"short"}', '{"password": null}'):
            with self.subTest(text=text):
                self.assertEqual(strict(text), text)

    def test_known_limit_numeric_value_is_redacted_as_unquoted(self):
        # A bare number under a secret-like key is treated as a secret. Documented limit, not a promise either way.
        self.assertNotIn("1234567890123", strict('{"token": 1234567890123}'))

    def test_value_on_the_next_line_is_covered(self):
        self.assertNotIn("synthetic-value-12345", strict('{"password":\n"synthetic-value-12345"}'))

    def test_known_limit_secrets_in_arrays_are_not_covered(self):
        arr = '{"passwords": ["synthetic-value-12345"]}'
        self.assertEqual(strict(arr), arr)

    def test_runtime_is_linear_enough(self):
        for text in ('"token"' * 30000 + '"password":"' + "a" * 100000, '"password"' + " " * 100000,
                     '{"password":"' + "\\\\" * 60000):
            t = time.time()
            strict(text)
            # Generous bound: this guards against quadratic blow-up, not against a slow
            # shared CI runner (macOS runners have measured ~3.1s for this case).
            self.assertLess(time.time() - t, 15)


if __name__ == "__main__":
    unittest.main()


class TestWholeValueRedacted(unittest.TestCase):
    """The part of a value after its first 8 characters must not survive, whatever character comes next."""

    TAILS = ("!tailSECRET9", "@tail#SECRET9", " tailSECRET9 more", '\\"tailSECRET9', "\\\\tailSECRET9", "%$^&*tailSECRET9")

    def test_quoted_values_double_and_single(self):
        for tail in self.TAILS:
            with self.subTest(tail=tail, kind="json"):
                out = strict('{"password": "Abcdefgh%s"}' % tail)
                self.assertNotIn("tailSECRET9", out)
                self.assertNotIn("Abcdefgh", out)
                self.assertTrue(out.startswith('{"password": "<REDACTED:') and out.endswith('>"}'), out)
            if '"' not in tail and "\\" not in tail:
                with self.subTest(tail=tail, kind="dict"):
                    out = strict("{'password': 'Abcdefgh%s'}" % tail)
                    self.assertNotIn("tailSECRET9", out)
                    self.assertTrue(out.endswith(">'}"), out)

    def test_shell_style_quoted_assignment(self):
        out = strict('PASSWORD="Abcdefgh!tailSECRET9" ./run')
        self.assertNotIn("tailSECRET9", out)
        self.assertTrue(out.endswith("./run"))

    def test_unquoted_value_with_trailing_punctuation_is_redacted_to_the_delimiter(self):
        self.assertEqual(strict("password=Abcdefgh!tailSECRET9,next=1").split(",")[1], "next=1")
        self.assertNotIn("tailSECRET9", strict("password=Abcdefgh!tailSECRET9,next=1"))
        self.assertNotIn("tailSECRET9", strict("API_KEY=Abcdefgh@tail#SECRET9; echo done"))
        self.assertTrue(strict("API_KEY=Abcdefgh@tailSECRET9; echo done").endswith("; echo done"))

    def test_long_quoted_values(self):
        val = "Ab1 " * 400  # 1,600 characters with spaces
        out = strict('{"password": "%s"}' % val)
        self.assertNotIn("Ab1", out)

    def test_long_value_over_2000_chars_is_redacted_whole(self):
        val = ("Ab1 " * 700) + "TAILMARK"  # 2,800 characters
        out = strict('{"password": "%s"}\nrest' % val)
        self.assertNotIn("TAILMARK", out)
        self.assertNotIn("Ab1", out)
        self.assertTrue(out.endswith('>"}\nrest'), out[-40:])

    def test_value_with_real_newlines(self):
        out = strict('{"private_key": "Abcdefgh\nSECOND-LINE-SECRET\nTHIRD"}\nrest')
        self.assertNotIn("SECOND-LINE-SECRET", out)
        self.assertNotIn("THIRD", out)
        self.assertTrue(out.endswith('>"}\nrest'), out)

    def test_apostrophe_inside_single_quoted_value(self):
        out = strict("{'password': 'abcdefgh it\\'s SECRETTAIL'}")
        self.assertNotIn("SECRETTAIL", out)

    def test_unterminated_quote_fails_closed_to_end_of_output(self):
        out = strict('ok line\n{"password": "Abcdefgh!tail SECRET and more\nnext line')
        self.assertTrue(out.startswith('ok line\n{"password": "<REDACTED:'))
        self.assertNotIn("SECRET", out)
        self.assertNotIn("next line", out)  # declared: everything after an unterminated secret value is replaced

    def test_value_with_no_closing_quote_within_20000_chars_fails_closed(self):
        out = strict('{"password": "' + "Ab1 " * 6000 + 'TAILMARK"}\nrest')
        self.assertNotIn("TAILMARK", out)
        self.assertNotIn("Ab1", out)

    def test_short_and_placeholder_values_do_not_swallow_the_rest(self):
        for text in ('{"password": "short"} tail text that must stay', '{"password": "${VALUE_FROM_ENV}"} tail text'):
            with self.subTest(text=text):
                self.assertEqual(strict(text), text)

    def test_runtime_with_many_unterminated_openers(self):
        for text in ('{"password": "' * 30000, "password='" * 30000):
            t = time.time()
            strict(text)
            # Generous bound: this guards against quadratic blow-up, not against a slow
            # shared CI runner (macOS runners have measured ~3.1s for this case).
            self.assertLess(time.time() - t, 15)


class TestEscapedJsonInsideJsonString(unittest.TestCase):
    """One level of escaping, as in a logged request body: {"body": "{\\"password\\": \\"value\\"}"}. Deeper nesting is not covered."""

    def dump(self, d):
        import json
        return json.dumps({"body": json.dumps(d)})

    def test_value_redacted_whole(self):
        for d in ({"password": "Abcdefgh!tailSECRET9", "user": "bob"}, {"api_key": "abc def ghi jkl SECRET9", "n": 1}):
            with self.subTest(d=d):
                out = strict(self.dump(d))
                self.assertNotIn("SECRET9", out)
                self.assertNotIn("Abcdefgh", out)
                self.assertIn("<REDACTED:GENERIC_ASSIGNMENT:", out)

    def test_other_fields_and_structure_stay(self):
        out = strict(self.dump({"password": "Abcdefgh!tailSECRET9", "user": "bob"}))
        self.assertIn('bob', out)
        self.assertTrue(out.endswith('"}'))

    def test_short_placeholder_and_benign_names_unchanged(self):
        for d in ({"password": "short"}, {"password": "${X_FROM_ENV}"}, {"token_count": "12345678"}, {"secret_name": "my-prod-secret-name"}):
            with self.subTest(d=d):
                text = self.dump(d)
                self.assertEqual(strict(text), text)

    def test_default_mode_unchanged(self):
        text = self.dump({"password": "Abcdefgh!tailSECRET9"})
        self.assertEqual(redact_secrets(text).text, text)

    def test_known_limit_two_levels_of_escaping_not_covered(self):
        import json
        text = json.dumps({"a": self.dump({"password": "Abcdefgh!tailSECRET9"})})
        self.assertIn("tailSECRET9", strict(text))

    def test_runtime(self):
        t = time.time()
        strict('{\\"password\\": \\"' * 30000)
        self.assertLess(time.time() - t, 3)


class TestEscapedJsonValueWithQuoteOrBackslash(unittest.TestCase):
    def dump(self, d):
        import json
        return json.dumps({"body": json.dumps(d)})

    def test_inner_quote_backslash_newline_fully_redacted(self):
        for v in ('abcdefgh"tailSECRET9', 'abcdefgh\\tailSECRET9', 'abcdefgh\\"tailSECRET9', 'abcdefgh\ntailSECRET9', 'ab"cd"ef"gh"ij tailSECRET9'):
            with self.subTest(v=v):
                out = strict(self.dump({"password": v, "user": "bob"}))
                self.assertNotIn("SECRET9", out)
                self.assertNotIn("abcdefgh", out)
                self.assertIn("bob", out)

    def test_runtime_many_backslashes(self):
        t = time.time()
        strict('{\\"password\\": \\"' + '\\' * 200000)
        strict('{\\"password\\": \\"' + 'a\\\\\\"' * 50000)
        self.assertLess(time.time() - t, 5)


class TestRawApostropheLimit(unittest.TestCase):
    def test_known_limit_unescaped_apostrophe_ends_single_quoted_value(self):
        out = strict("{'password': 'abcdefgh'tailSECRET9'}")
        self.assertNotIn("abcdefgh", out)
        self.assertIn("tailSECRET9", out)
