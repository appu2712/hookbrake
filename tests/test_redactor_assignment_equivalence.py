"""The keyword-window search for strict assignment patterns must match plain pattern.sub. Synthetic text only."""
import random
import time
import unittest

import hookbrake.redactor as R


def reference(text, strict=True):
    """Original behaviour: every pattern applied with re.sub (assignment patterns scan every boundary)."""
    saved = R._sub_assignment
    R._sub_assignment = lambda pattern, repl, t: pattern.sub(repl, t)
    try:
        return R.redact_secrets(text, strict=strict).text
    finally:
        R._sub_assignment = saved


PIECES = ["password", "PASSWORD", "api_key", "secret", "TOKEN", "access-key", "private_key", "x", "ab", "a.b", "_",
          "-", ".", " ", "\n", "=", ":", '"', "'", "\\\"", "\\", "value1234567", "abcdefgh", "<REDACTED:X:abc123>",
          "your_key", "changeme", "{{", "$", "TOKEN_COUNT", "my.db.password", "A" * 45, "k=", ": ", "= \""]


class TestEquivalence(unittest.TestCase):
    def test_random_texts_match_reference(self):
        rnd = random.Random(7)
        for _ in range(4000):
            text = "".join(rnd.choice(PIECES) for _ in range(rnd.randint(1, 40)))
            with self.subTest(text=text):
                self.assertEqual(R.redact_secrets(text, strict=True).text, reference(text))

    def test_known_shapes(self):
        for text in ['password = "abcdefgh12"', "api_key: 'abcdefgh12' and TOKEN=\"zzzzzzzzzzz\"",
                     'x' * 41 + 'secret="abcdefghij"', 'a.' * 30 + 'PASSWORD: "abcdefghij" tail',
                     '{\\"token\\": \\"abcdefghijk\\"}', 'secret="no closing quote here at all']:
            with self.subTest(text=text):
                self.assertEqual(R.redact_secrets(text, strict=True).text, reference(text))


    def test_keyword_at_end_is_fast(self):
        sizes = []
        for n in (200000, 1000000):
            s = "a." * (n // 2) + ' password="abcdefgh"'
            t0 = time.time()
            R.redact_secrets(s, strict=True)
            sizes.append(time.time() - t0)
        self.assertLess(sizes[1], 5.0, sizes)
