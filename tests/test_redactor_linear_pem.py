"""A BEGIN marker with no END marker anywhere after it no longer makes the PEM match rescan to the end of the text for
every later BEGIN marker (that was quadratic). Matches are unchanged, including that an unterminated key is not redacted."""
import time
import unittest

from hookbrake.redactor import redact_secrets

KEY = "-----BEGIN PRIVATE KEY-----\nMIIabc123\n-----END PRIVATE KEY-----"


class TestPemLinear(unittest.TestCase):
    def red(self, s):
        return redact_secrets(s).text

    def test_key_redacted(self):
        self.assertNotIn("MIIabc123", self.red(KEY))

    def test_variants_redacted(self):
        for kind in ("RSA ", "EC ", "ENCRYPTED ", "OPENSSH ", ""):
            s = "-----BEGIN %sPRIVATE KEY-----\nxyz789\n-----END %sPRIVATE KEY-----" % (kind, kind)
            self.assertNotIn("xyz789", self.red(s), kind)

    def test_unterminated_key_not_redacted(self):
        s = "-----BEGIN PRIVATE KEY-----\nMIIabc123"
        self.assertEqual(self.red(s), s)

    def test_end_before_begin_not_a_match(self):
        s = "-----END PRIVATE KEY-----\n-----BEGIN PRIVATE KEY-----\nMIIabc123"
        self.assertEqual(self.red(s), s)

    def test_two_keys_both_redacted(self):
        out = self.red(KEY + "\nmiddle\n" + KEY.replace("MIIabc123", "second99"))
        self.assertNotIn("MIIabc123", out)
        self.assertNotIn("second99", out)
        self.assertIn("middle", out)

    def test_stray_begins_then_key_redacts_through_first_end(self):
        out = self.red("-----BEGIN PRIVATE KEY-----\nlost\n" + KEY)
        self.assertNotIn("lost", out)
        self.assertNotIn("MIIabc123", out)

    def test_text_after_last_end_kept(self):
        self.assertTrue(self.red(KEY + " tail").endswith(" tail"))

    def test_many_begins_without_end_stay_fast(self):
        s = "-----BEGIN PRIVATE KEY-----" * 5000
        t = time.time()
        self.assertEqual(self.red(s), s)
        self.assertLess(time.time() - t, 5)

    def test_many_begins_then_key_stay_fast(self):
        s = "-----BEGIN PRIVATE KEY-----" * 5000 + KEY
        t = time.time()
        self.assertNotIn("MIIabc123", self.red(s))
        self.assertLess(time.time() - t, 5)


if __name__ == "__main__":
    unittest.main()
