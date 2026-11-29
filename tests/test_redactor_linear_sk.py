import time
import unittest

from hookbrake.redactor import redact_secrets


class TestLegacySkKeyRedaction(unittest.TestCase):
    def test_key_with_two_digits_in_the_token_is_redacted(self):
        for key in ("sk-abcdefghijklmnop12qrstuvwxyz", "sk-" + "a1" * 12):
            self.assertNotIn(key, redact_secrets("OPENAI=" + key + " end").text)

    def test_plain_words_and_short_tokens_are_not_redacted(self):
        for s in ("const sk-migration-script-for-billing-v2 = 1;", "sk-" + "a" * 25, "docs: explain sk- prefixed keys"):
            self.assertEqual(redact_secrets(s).text, s)

    def test_behaviour_is_unchanged_when_digits_are_later_on_the_line(self):
        # The pattern has always treated a legacy sk- token as a key when two digits follow sk- on the same line,
        # not only inside the token. That is kept (conservative); only the cost changed from quadratic to linear.
        for s in ("sk-abcdefghijklmnopqrstuvwxyz and 12 more", "sk-abcdefghijklmnopqrstuvwxyz1 then 5",
                  "a1 sk-" + "c" * 22 + "\n" + "sk-" + "d" * 22 + " 99"):
            self.assertNotEqual(redact_secrets(s).text, s, s)
        # digits only on a different line do not count
        s = "sk-" + "e" * 25 + "\nline 12 34"
        self.assertEqual(redact_secrets(s).text, s)

    def test_unicode_digits_count_like_before(self):
        # the old pattern used \\d, which matches any Unicode decimal digit; the line check keeps that
        s = "sk-" + "f" * 25 + " \u0663\u0664"
        self.assertNotEqual(redact_secrets(s).text, s)

    def test_crlf_and_newline_line_boundaries(self):
        self.assertNotEqual(redact_secrets("sk-" + "g" * 25 + " 1 2\r\n").text, "sk-" + "g" * 25 + " 1 2\r\n")
        s = "sk-" + "g" * 25 + "\r1 2"
        self.assertNotEqual(redact_secrets(s).text, s)  # a bare \r is not a line break for the old pattern
        s = "sk-" + "g" * 25 + "\r\n1 2"
        self.assertEqual(redact_secrets(s).text, s)  # digits after \n are on the next line

    def test_many_sk_prefixes_on_one_line_stay_fast(self):
        # the old pattern rescanned the rest of the line for every candidate (quadratic); 400 KB took tens of seconds
        s = ("sk-" + "a" * 30 + " ") * 12_000
        t = time.time()
        redact_secrets(s)
        self.assertLess(time.time() - t, 10)
