import re
import unittest

from hookbrake.compactor import compact_output


def run(n, ids_only=False):
    body = "".join(f"___ test_f{i} ___\n>       assert {i} == 0\nE       assert {i} == 0\ntests/test_f.py:{i}: AssertionError\n" for i in range(n))
    ok = "\n".join(f"tests/test_ok_{i}.py ....................  [{i // 4}%]" for i in range(400))
    return (ok + "\n=== FAILURES ===\n" + ("" if ids_only else body) + "=== short test summary info ===\n"
            + "\n".join(f"FAILED tests/test_f.py::test_f{i} - assert {i} == 0" for i in range(n)) + f"\n=== {n} failed, 400 passed in 9s ===")


def listed(text, n):
    return {i for i in range(n) if re.search(rf"test_f{i}\b", text)}


class TestFailureIds(unittest.TestCase):
    def test_every_id_listed_up_to_the_budget(self):
        for n in (30, 40, 60):
            with self.subTest(n=n):
                r = compact_output(run(n), 4000)
                self.assertEqual(listed(r.text, n), set(range(n)))
                self.assertIn(f"{n} failed, 400 passed", r.text)

    def test_100_ids_fit_by_shortening_and_say_so(self):
        r = compact_output(run(100, ids_only=True), 4000)
        self.assertEqual(listed(r.text, 100), set(range(100)))
        self.assertIn("100 failed, 400 passed", r.text)
        self.assertLessEqual(len(r.text), 4200)

    def test_overflow_is_honest(self):
        for n in (300, 1000):
            with self.subTest(n=n):
                r = compact_output(run(n, ids_only=True), 4000)
                got = listed(r.text, n)
                self.assertLess(len(got), n)
                self.assertIn("the rest are only in the raw log", r.text)
                self.assertIn(f"{n} failed, 400 passed", r.text)
                self.assertIn("test_f0", r.text)
                self.assertIn(f"test_f{n - 1}", r.text)
                self.assertLessEqual(len(r.text), 4400)

    def test_budget_is_not_unlimited(self):
        r = compact_output(run(2000, ids_only=True), 4000)
        self.assertLessEqual(len(r.text), 4400)


class TestHugeLines(unittest.TestCase):
    def test_markers_at_start_middle_and_end_all_survive(self):
        line = "x" * 20000 + " Error: first cause " + "y" * 20000 + " Error: middle cause " + "z" * 20000 + " Error: last cause " + "w" * 20000
        out = compact_output("head\n" + line + "\ntail", 4000).text
        for s in ("first cause", "middle cause", "last cause"):
            self.assertIn(s, out)
        self.assertLess(len(out), 1500)
        self.assertIn("hookbrake clipped", out)

    def test_many_markers_keep_first_middle_last(self):
        line = " ".join(f"error number {i}" for i in range(3000))
        out = compact_output(line, 4000).text
        for s in ("error number 0 ", "error number 2999", "error number 15"):
            self.assertIn(s, out)

    def test_no_marker_keeps_start_middle_end_windows(self):
        line = "a" * 25000 + " the real cause is here " + "b" * 25000
        out = compact_output(line, 4000).text
        self.assertIn("the real cause is here", out)
        self.assertIn("hookbrake clipped", out)

    def test_clipping_is_linear(self):
        import time
        line = "error " * 400000
        t = time.time()
        compact_output(line, 4000)
        self.assertLess(time.time() - t, 3)


if __name__ == "__main__":
    unittest.main()


class TestPrefilterMatchesRegex(unittest.TestCase):
    def test_prefilter_never_hides_a_regex_match(self):
        import random
        from hookbrake import compactor as c
        frags = ["FAILED", "x", "Error:", "  at foo(bar.js:1)", "--> src/a.rs:3", " \u00d7 t", "E   assert 1", "timed out", "Time out", "exit code 2",
                 "undefined reference", "cannot", "NOT FOUND", "Traceback (most recent call last):", "=== FAILURES ===", "ERR!", "segmentation fault",
                 "0 errors", "ok", "panic", "FATAL", "denied", "refused", "killed", "aborted", "exception", " ", "\t"]
        rnd = random.Random(7)
        for _ in range(20000):
            ln = "".join(rnd.choice(frags) for _ in range(rnd.randint(1, 4)))
            want = bool(c._FAILURE_MARKER.search(ln)) and not c._ZERO_ERRORS.search(ln)
            self.assertEqual(c._line_is_failure(ln), want, ln)
            self.assertEqual(c._line_is_warning(ln), bool(c._WARNING_MARKER.search(ln)), ln)
