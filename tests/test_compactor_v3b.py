"""v3b call-reduction digest: with more failures than the representative cap, the digest must still inline the
COMPLETE failed-test id list and say what it captured, because every archive retrieval is an extra agent turn
whose prefix re-billing dwarfs the compaction saving (measured on LV3-typ: 3-7 retrieval calls per run at
~35-38k cached tokens per turn)."""
import unittest

from hookbrake.compactor import compact_output


def _pytest_run(n):
    fl = "".join(f"___ test_f{i} ___\n    def t():\n        x = {i}\n>       assert x == 0\nE       assert {i} == 0\n\ntests/test_f.py:{i}: AssertionError\n" for i in range(n))
    ok = "\n".join(f"tests/test_ok_{i}.py ....................  [{i // 4}%]" for i in range(400))
    return ("=== test session starts ===\n" + ok + "\n=== FAILURES ===\n" + fl + "=== short test summary info ===\n"
            + "\n".join(f"FAILED tests/test_f.py::test_f{i} - assert {i} == 0" for i in range(n)) + f"\n=== {n} failed, 400 passed in 9s ===")


class TestV3BCompleteIdList(unittest.TestCase):
    def test_all_failed_ids_inline_even_when_many(self):
        n = 300
        r = compact_output(_pytest_run(n), 4000)
        self.assertTrue(r.was_compacted)
        self.assertLess(r.final_chars, r.original_chars)
        self.assertIn(f"all {n} failed/errored tests, grouped by file", r.text)
        import re as _re
        block = r.text[r.text.index("failed/errored tests, grouped by file"):]
        names = set(_re.findall(r"test_f\d+", block))
        missing = [i for i in range(n) if f"test_f{i}" not in names]
        self.assertEqual(missing, [])

    def test_note_says_ids_are_inline(self):
        r = compact_output(_pytest_run(300), 4000)
        self.assertIn("need no lookup", r.text)
        self.assertIn("raw log only for source context", r.text)

    def test_representative_tracebacks_still_shown(self):
        r = compact_output(_pytest_run(300), 4000)
        self.assertIn("hookbrake: full detail", r.text)

    def test_ids_without_summary_fall_back_to_section_names(self):
        n = 60
        fl = "".join(f"___ test_g{i} ___\n    def t():\n>       assert a == b\nE       assert {i} == 0\n\ntests/test_g.py:{i}: AssertionError\n" for i in range(n))
        text = "=== test session starts ===\n=== FAILURES ===\n" + fl + f"=== {n} failed in 9s ==="
        r = compact_output(text, 4000)
        # v3f: every line of this log is decisive, so the keeper's block reaches the ratio guard and the log
        # comes back untouched; the section names are then all present rather than named in a summary.
        if not r.was_compacted:
            self.assertEqual(r.strategy, "decisive_ratio_passthrough")
            self.assertIn("___ test_g0 ___", r.text)
            self.assertIn("___ test_g59 ___", r.text)
            return
        self.assertTrue(r.was_compacted)
        self.assertIn("grouped by file", r.text)


class TestV3BLongIdList(unittest.TestCase):
    def test_long_list_counts_big_files_and_names_small_ones(self):
        long = "x" * 60
        big = "".join(f"___ test_big_{long}_{i} ___\n>       assert 1 == 0\nE       assert 1 == 0\n\ntests/test_big.py:{i}: AssertionError\n" for i in range(200))
        odd = "___ test_odd_one ___\n>       assert 2 == 0\nE       assert 2 == 0\n\ntests/test_odd.py:1: AssertionError\n"
        summ = "\n".join(f"FAILED tests/test_big.py::test_big_{long}_{i}" for i in range(200)) + "\nFAILED tests/test_odd.py::test_odd_one"
        text = "=== test session starts ===\n=== FAILURES ===\n" + big + odd + "=== short test summary info ===\n" + summ + "\n=== 201 failed in 9s ==="
        r = compact_output(text, 4000)
        # Identity before detail: 200 ids of 60 characters each do not fit the id list's 8,000-character cap, and a
        # digest that named some of them and not others is the half-view the rules forbid, so this log passes through
        # whole and every failure is named. The old assertion expected the id block to count the big file's failures
        # under their shared first error line, which named the group rather than the failures.
        self.assertFalse(r.was_compacted, r.strategy)
        for i in (0, 199):
            self.assertIn(f"test_big_{long}_{i}", r.text)
        self.assertIn("test_odd_one", r.text)

    def test_no_dominant_error_counts_big_files_and_names_small_ones(self):
        long = "x" * 60
        big = "".join(f"___ test_big_{long}_{i} ___\n>       assert {i} == 0\nE       assert {i} == 0\n\ntests/test_big.py:{i}: AssertionError\n" for i in range(200))
        odd = "___ test_odd_one ___\n>       assert 2 == 0\nE       assert 2 == 0\n\ntests/test_odd.py:1: AssertionError\n"
        summ = "\n".join(f"FAILED tests/test_big.py::test_big_{long}_{i}" for i in range(200)) + "\nFAILED tests/test_odd.py::test_odd_one"
        text = "=== test session starts ===\n=== FAILURES ===\n" + big + odd + "=== short test summary info ===\n" + summ + "\n=== 201 failed in 9s ==="
        r = compact_output(text, 4000)
        # Same rule, no dominant error to group under: the ids do not fit the cap, so the log passes through whole
        # rather than arriving as a digest that names some failures and not others.
        self.assertFalse(r.was_compacted, r.strategy)
        for i in (0, 199):
            self.assertIn(f"test_big_{long}_{i}", r.text)
        self.assertIn("test_odd_one", r.text)


if __name__ == "__main__":
    unittest.main()
