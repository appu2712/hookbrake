import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import hookbrake.config as cfgmod


@unittest.skipIf(cfgmod.tomllib is None, "no full TOML parser (tomllib or tomli) installed")
class TestFullTomlParser(unittest.TestCase):
    def test_inline_table_array_of_tables_numbers_and_dates_parse(self):
        with tempfile.TemporaryDirectory() as w:
            p = Path(w, "config.toml")
            p.write_text('x = { a = 1 }\nd = 2026-01-01\nn = [1, 2]\nmax_identical_retries = 2\n[[t]]\nk = 1\n', encoding="utf-8")
            data = cfgmod._read_toml_file(p)
            self.assertEqual(data["max_identical_retries"], 2)
            self.assertEqual(data["x"], {"a": 1})


class TestFallbackStillFailsClosed(unittest.TestCase):
    def test_inline_table_errors_when_no_full_parser(self):
        with tempfile.TemporaryDirectory() as w:
            p = Path(w, "config.toml")
            p.write_text("x = { a = 1 }\n", encoding="utf-8")
            with mock.patch.object(cfgmod, "tomllib", None):
                with self.assertRaises(cfgmod.ConfigError):
                    cfgmod._read_toml_file(p)
