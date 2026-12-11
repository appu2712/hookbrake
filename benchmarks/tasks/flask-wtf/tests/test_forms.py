import sys
import pathlib
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from forms import Form


def make(**kw):
    f = Form(**kw)
    for name in kw:
        f.fields[name].min_len = 3
    return f


class Forms(unittest.TestCase):
    def test_short_value_is_rejected(self):
        f = make(name="ab")
        self.assertFalse(f.validate())
        self.assertIn("name", f.errors)

    def test_long_value_is_accepted(self):
        f = make(name="abcd")
        self.assertTrue(f.validate())
        self.assertEqual(f.errors, {})

    def test_all_short_values_rejected(self):
        for value in ("a", "ab", ""):
            with self.subTest(value=value):
                self.assertFalse(make(name=value).validate())
