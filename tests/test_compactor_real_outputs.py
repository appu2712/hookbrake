"""Real recorded noisy outputs: compaction keeps the failure evidence and the
final summary, and the loss is documented (passing-item names are dropped).

Fixture provenance (source-backed, not hand-authored):
- noisy_pytest_1fail59pass.txt: real `pytest -v --tb=long` run (60 tests,
  1 failure) recorded during wrapper development runs 2026-11-29; paths sanitized.
- build_gcc_errors.txt: real `gcc -Wall -Wextra -c` output on a broken C file.
- long_traceback.txt: real CPython traceback, 149 distinct frames; path sanitized.
No exact size assertions: timing/progress text varies between executions.
"""
import unittest
from pathlib import Path

from hookbrake.compactor import compact_output

FIX = Path(__file__).resolve().parent / "fixtures"


def load(name):
    return (FIX / name).read_text(encoding="utf-8")


class TestRealOutputs(unittest.TestCase):
    def check(self, name, text, must_keep):
        self.assertGreater(len(text), 4_000, f"{name}: fixture must exceed threshold")
        r = compact_output(text, threshold_chars=4_000)
        self.assertLess(len(r.text), len(text), f"{name}: must actually shrink")
        for m in must_keep:
            with self.subTest(case=name, keep=m):
                self.assertIn(m, r.text)
        return r

    def test_real_verbose_pytest(self):
        self.check(
            "real verbose pytest",
            load("noisy_pytest_1fail59pass.txt"),
            must_keep=(
                "test_empty_name_not_allowed",
                "DID NOT RAISE",
                "tests/test_blueprints.py:260",
                "1 failed, 59 passed",
            ),
        )

    def test_real_gcc_build_errors(self):
        self.check(
            "real gcc build errors",
            load("build_gcc_errors.txt"),
            must_keep=("error:", "undefined_helper_"),
        )

    def test_real_long_traceback(self):
        self.check(
            "real long traceback",
            load("long_traceback.txt"),
            must_keep=(
                "RuntimeError: deep root cause: database handle invalidated",
                "layer_0",
            ),
        )


if __name__ == "__main__":
    unittest.main()


class TestDocumentedLoss(unittest.TestCase):
    """What compaction deliberately drops. These assertions pin the CURRENT
    documented loss profile so a change in what is dropped is a visible,
    reviewable test change - not silent behavior drift."""

    def test_passing_item_names_dropped(self):
        raw = load("noisy_pytest_1fail59pass.txt")
        r = compact_output(raw, threshold_chars=4_000)
        self.assertIn("test_blueprint_specific_error_handling PASSED", raw)
        self.assertNotIn("test_blueprint_specific_error_handling PASSED", r.text)
