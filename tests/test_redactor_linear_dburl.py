"""The database-URL password match no longer retries a greedy scan for every scheme prefix that has no '@host' on its
line (that was quadratic). A per-line index of the last '@host' is used instead. Matches are unchanged."""
import time
import unittest

from hookbrake.redactor import redact_secrets


class TestDbUrlLinear(unittest.TestCase):
    def red(self, s):
        return redact_secrets(s).text

    def test_plain_url_password_redacted(self):
        self.assertNotIn("s3cret", self.red("postgres://u:s3cret@db.example/x"))

    def test_all_schemes_redacted(self):
        for sch in ("postgres", "postgresql", "mysql", "mongodb+srv", "mongodb", "redis", "amqp"):
            self.assertNotIn("pw1", self.red(sch + "://u:pw1@h.example"), sch)

    def test_no_host_at_sign_untouched(self):
        s = "postgres://u:pw1 and nothing else"
        self.assertEqual(self.red(s), s)

    def test_at_followed_by_non_host_char_untouched(self):
        for tail in ("@ x", "@", "@/x", "@\u00e9x"):
            s = "postgres://u:pw1" + tail
            self.assertEqual(self.red(s), s, tail)

    def test_at_on_next_line_not_used(self):
        s = "postgres://u:pw1\n@h.example"
        self.assertEqual(self.red(s), s)

    def test_greedy_to_last_valid_host_at(self):
        out = self.red("postgres://u:pw1@x@h.example tail")
        self.assertNotIn("pw1", out)
        self.assertNotIn("@x", out)
        self.assertIn("@h.example tail", out)

    def test_last_at_not_host_falls_back_to_earlier(self):
        out = self.red("postgres://u:pw1@h.example and mail @ later")
        self.assertNotIn("pw1", out)

    def test_skipped_candidate_then_valid_one_on_same_line(self):
        out = self.red("postgres://a: junk postgres://b:pw2@h.example")
        self.assertNotIn("pw2", out)

    def test_skipped_candidate_across_line_then_valid(self):
        out = self.red("postgres://a:\npostgres://b:pw3@h.example")
        self.assertNotIn("pw3", out)

    def test_already_redacted_guard(self):
        s = "postgres://u:<REDACTED:x>@h.example"
        self.assertEqual(self.red(s), self.red(self.red(s)))

    def test_empty_password_needs_one_char(self):
        s = "postgres://u:@h.example"
        self.assertEqual(self.red(s), s)

    def test_many_prefixes_without_host_stay_fast(self):
        s = "postgres://a:" * 15000
        t = time.time()
        self.assertEqual(self.red(s), s)
        self.assertLess(time.time() - t, 5)

    def test_many_prefixes_then_valid_host_stay_fast(self):
        s = "postgres://a:" * 15000 + "x@h.example"
        t = time.time()
        self.assertNotIn("x@h", self.red(s))
        self.assertLess(time.time() - t, 5)


if __name__ == "__main__":
    unittest.main()
