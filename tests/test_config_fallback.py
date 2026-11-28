import unittest
from hookbrake.config import _parse_toml_fallback


class TestTomlFallbackStrict(unittest.TestCase):
    def test_valid(self):
        d = _parse_toml_fallback('a = 3\nb = true\nc = "x"\n[s]\nd = 1.5\n')
        self.assertEqual(d, {"a": 3, "b": True, "c": "x", "s": {"d": 1.5}})

    def test_single_line_array(self):
        self.assertEqual(_parse_toml_fallback('p = ["a", \'b\']\n'), {"p": ["a", "b"]})

    def test_hash_and_comma_inside_strings(self):
        d = _parse_toml_fallback('a = "x # y"  # real comment\np = ["a,b", "c#d"]\nq = \'s#t\'\n')
        self.assertEqual(d, {"a": "x # y", "p": ["a,b", "c#d"], "q": "s#t"})

    def test_escaped_quote(self):
        self.assertEqual(_parse_toml_fallback('a = "say \\"hi\\""\n'), {"a": 'say "hi"'})

    def test_unsupported_constructs_fail_clearly(self):
        for bad in ('a = {b=1}\n', 'a = 0x10\n', '[[t]]\n', 'a = """x\n', 'a = "open\n'):
            with self.assertRaises(ValueError, msg=bad):
                _parse_toml_fallback(bad)

    def test_malformed_raises(self):
        for bad in ("broken = [\n", "just words\n", "[sec\n", "k =\n", "k = bareword\n"):
            with self.assertRaises(ValueError, msg=bad):
                _parse_toml_fallback(bad)


if __name__ == "__main__":
    unittest.main()


class TestFallbackParity(unittest.TestCase):
    def test_quoted_key_unquoted(self):
        self.assertEqual(_parse_toml_fallback('"redact_secrets" = false\n'), {"redact_secrets": False})

    def test_trailing_garbage_after_string_rejected(self):
        for bad in ('x = "a" "b"\n', "x = 'a' 'b'\n"):
            with self.assertRaises(ValueError, msg=bad):
                _parse_toml_fallback(bad)

    def test_escapes_decoded(self):
        self.assertEqual(_parse_toml_fallback('x = "a\\nb\\"c"\n'), {"x": 'a\nb"c'})
