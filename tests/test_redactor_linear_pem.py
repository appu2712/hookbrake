"""A BEGIN marker with no END marker anywhere after it no longer makes the PEM match rescan to the end of the text for
every later BEGIN marker (that was quadratic).

Behaviour change (audit SEC-06, approved): an unterminated key IS redacted now, to the end of the output. A key whose
print was cut off is still a key, and the old behaviour left its body in the clear. The linear-time property is kept:
the first unterminated BEGIN consumes the rest of the text, so the scan still visits it once."""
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

    def test_unterminated_key_is_redacted_to_the_end(self):
        s = "-----BEGIN PRIVATE KEY-----\nMIIabc123"
        out = self.red(s)
        self.assertNotIn("MIIabc123", out)
        self.assertIn("<REDACTED:PEM_PRIVATE_KEY:", out)

    def test_a_stray_end_before_a_begin_does_not_stop_the_begin_being_redacted(self):
        s = "-----END PRIVATE KEY-----\n-----BEGIN PRIVATE KEY-----\nMIIabc123"
        out = self.red(s)
        self.assertNotIn("MIIabc123", out)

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
        out = self.red(s)
        self.assertIn("<REDACTED:PEM_PRIVATE_KEY:", out)  # fail closed: no END means redact to the end
        self.assertLess(time.time() - t, 5)

    def test_many_begins_then_key_stay_fast(self):
        s = "-----BEGIN PRIVATE KEY-----" * 5000 + KEY
        t = time.time()
        self.assertNotIn("MIIabc123", self.red(s))
        self.assertLess(time.time() - t, 5)


if __name__ == "__main__":
    unittest.main()
