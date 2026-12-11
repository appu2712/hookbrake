import sys
import pathlib
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "vendor"))

from app.text import url_for, tag_for


class Text(unittest.TestCase):
    def test_url_for(self):
        for title, expected in [("Hello World", "/p/hello-world"), ("A B  C", "/p/a-b-c"), ("Unicode Text", "/p/unicode-text")]:
            with self.subTest(title=title):
                self.assertEqual(url_for(title), expected)

    def test_tag_for(self):
        self.assertEqual(tag_for("Hello World"), "hello_world")
