"""The bearer-token check (a digit, '.', '_' or '-' later on the line) is computed once per line, not by a lookahead
that rescans the rest of the line for every candidate. Behaviour is unchanged."""
import time
import unittest

from hookbrake.redactor import redact_secrets


class TestBearerLinear(unittest.TestCase):
    def test_token_with_marker_char_redacted(self):
        s = "Authorization: Bearer abcdefghijklmnop12"
        self.assertNotIn("abcdefghijklmnop12", redact_secrets(s).text)

    def test_dotted_token_redacted(self):
        s = "Bearer abcdefghijklmnopqr.stuvwx"
        self.assertNotIn("abcdefghijklmnopqr", redact_secrets(s).text)

    def test_letters_only_stays_untouched_even_with_marker_later_on_line(self):
        s = "Bearer abcdefghijklmnopqr and then 7"
        self.assertEqual(redact_secrets(s).text, s)

    def test_letters_only_without_marker_untouched(self):
        s = "Bearer abcdefghijklmnopqr and then done"
        self.assertEqual(redact_secrets(s).text, s)

    def test_marker_only_on_next_line_not_counted(self):
        s = "Bearer abcdefghijklmnopqr\nline 2 has 12"
        self.assertEqual(redact_secrets(s).text, s)

    def test_bearer_inside_skipped_token_across_line_break_still_found(self):
        # the first candidate is skipped (no marker on its line); its \s+ can reach the next line, where a token
        # with a marker sits after a second "Bearer" that is part of the first token's text
        s = "xBearer VQKyLQsDLSvVIJBearer \nsk-bbbbbbbbbbbbbbbbbbbbbb12pT0BgTg"
        self.assertNotIn("sk-bbbbbbbbbbbbbbbbbbbbbb12pT0BgTg", redact_secrets(s).text)

    def test_many_candidates_on_one_line_is_fast(self):
        for s in ("Bearer " * 60000, ("Bearer " + "a" * 20 + " ") * 15000):
            t = time.time()
            redact_secrets(s)
            self.assertLess(time.time() - t, 10)


if __name__ == "__main__":
    unittest.main()
