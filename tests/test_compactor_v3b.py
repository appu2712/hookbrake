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
        self.assertIn(f"all {n} failed/errored tests, one per line", r.text)
        missing = [i for i in range(n) if f"tests/test_f.py::test_f{i}" not in r.text]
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
        self.assertTrue(r.was_compacted)
        self.assertIn("one per line", r.text)


if __name__ == "__main__":
    unittest.main()
