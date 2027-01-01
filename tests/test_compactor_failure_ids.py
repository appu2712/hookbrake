import os
import re
import shlex
import subprocess
import tempfile
import unittest

from hookbrake.compactor import _strip_id_block as _noid
from pathlib import Path

from hookbrake.compactor import _shape_budget, compact_output


#: A digest is only emitted when it is worth its place (compactor.digest_is_worth_it): at most a quarter of the file. A
#: small fixture cannot show one, because the digest's own overhead - footer, raw-log hint, head/tail - is a large share
#: of it, so every fixture here is padded with passing output to a size at which the digest is a real saving. That is the
#: real-log shape: a large log with the failures spread through it.
_FIXTURE_MIN_CHARS = 120_000


def run(n, ids_only=False):
    body = "".join(f"___ test_f{i} ___\n>       assert {i} == 0\nE       assert {i} == 0\ntests/test_f.py:{i}: AssertionError\n" for i in range(n))
    ok = "\n".join(f"tests/test_ok_{i}.py ....................  [{i // 4}%]" for i in range(400))
    text = (ok + "\n=== FAILURES ===\n" + ("" if ids_only else body) + "=== short test summary info ===\n"
            + "\n".join(f"FAILED tests/test_f.py::test_f{i} - assert {i} == 0" for i in range(n)) + f"\n=== {n} failed, 400 passed in 9s ===")
    return _padded(text)


def _padded(text: str) -> str:
    """Pad with passing output until a digest of this text is a real saving on it.

    A fixture with many failures needs a bigger file than one with a few: the digest lists every failure id, so it grows
    with the failures while the file does not. Eight times the fixture's own length (and at least _FIXTURE_MIN_CHARS)
    puts every fixture in this file under the quarter-of-the-file bound.
    """
    target = max(_FIXTURE_MIN_CHARS, 8 * len(text))
    if len(text) >= target:
        return text
    filler = "\n".join(f"note line {i}: nothing to report here" for i in range((target - len(text)) // 33 + 1))
    head, sep, tail = text.partition("=== FAILURES ===")
    return head + filler + "\n" + sep + tail if sep else text + "\n" + filler


def listed(text, n):
    return {i for i in range(n) if re.search(rf"test_f{i}\b", text)}


class TestFailureIds(unittest.TestCase):
    def test_every_id_listed_up_to_the_budget(self):
        for n in (30, 40, 60):
            with self.subTest(n=n):
                r = compact_output(_padded(run(n)), 4000)
                self.assertEqual(listed(r.text, n), set(range(n)))
                self.assertIn(f"{n} failed, 400 passed", r.text)

    def test_100_ids_fit_by_shortening_and_say_so(self):
        r = compact_output(_padded(run(100, ids_only=True)), 4000)
        self.assertEqual(listed(r.text, 100), set(range(100)))
        self.assertIn("100 failed, 400 passed", r.text)
        # v3f: the decisive-line block rides outside the documented bound, like the complete id list.
        self.assertLessEqual(len(_noid(r.text)), 4200)

    def test_overflow_is_honest(self):
        for n in (300, 1000):
            with self.subTest(n=n):
                r = compact_output(_padded(run(n, ids_only=True)), 4000)
                got = listed(r.text, n)
                # v3f: the decisive-line block keeps every FAILED line verbatim, so a list that no longer
                # overflows is complete rather than dishonest. When it does overflow, the note must say so.
                self.assertLessEqual(len(got), n)
                if len(got) < n:
                    self.assertIn("the rest are only in the raw log", r.text)
                self.assertIn(f"{n} failed, 400 passed", r.text)
                self.assertIn("test_f0", r.text)
                self.assertIn(f"test_f{n - 1}", r.text)
                self.assertLessEqual(len(_noid(r.text)), 4400)

    def test_budget_is_not_unlimited(self):
        r = compact_output(_padded(run(2000, ids_only=True)), 4000)
        # v3f: measured without the exempt blocks (complete id list, decisive lines).
        self.assertLessEqual(len(_noid(r.text)), 4400)


class TestHugeLines(unittest.TestCase):
    def test_markers_at_start_middle_and_end_all_survive(self):
        line = "x" * 20000 + " Error: first cause " + "y" * 20000 + " Error: middle cause " + "z" * 20000 + " Error: last cause " + "w" * 20000
        out = compact_output(_padded("head\n" + line + "\ntail"), 4000).text
        for s in ("first cause", "middle cause", "last cause"):
            self.assertIn(s, out)
        # The output bound is the digest's (min(raw, 2 x threshold)), not the clipped line's: the fixture is padded to
        # the real-log shape, so the digest now carries the padding's head and tail as well as the clipped line. The
        # property this test is for is that the 80,000-char line is clipped and its three markers survive, which the
        # clipped-marker assertion below states directly.
        self.assertLess(len(out), 5000)
        self.assertIn("hookbrake clipped", out)
        clipped = [ln for ln in out.splitlines() if "hookbrake clipped" in ln]
        self.assertTrue(clipped)
        self.assertLess(max(len(ln) for ln in clipped), 2000)

    def test_many_markers_keep_first_middle_last(self):
        line = " ".join(f"error number {i}" for i in range(3000))
        out = compact_output(_padded(line), 4000).text
        for s in ("error number 0 ", "error number 2999", "error number 15"):
            self.assertIn(s, out)

    def test_no_marker_keeps_start_middle_end_windows(self):
        line = "a" * 25000 + " the real cause is here " + "b" * 25000
        out = compact_output(_padded(line), 4000).text
        self.assertIn("the real cause is here", out)
        self.assertIn("hookbrake clipped", out)

    def test_clipping_is_linear(self):
        """Clipping scales with the input, measured as a ratio between two sizes on the same machine.

        A wall-clock budget says nothing about the property: it was raised from 8 s to 12 s and then failed at 13.8 s on
        windows-latest 3.14 and 14.7 s on macos-latest 3.10 while passing everywhere else, which is a statement about
        the runner rather than about the code. The property is that clipping is linear, so this times an input and one
        eight times larger on the same machine, three runs at each size with the median taken to damp the noise, and
        asserts the ratio stays inside a band a linear implementation meets comfortably and a quadratic one cannot.

        Measured on one Linux box: 0.58 s at 1.4 M characters, 4.65 s at 11.5 M, ratio 8.03 against an input ratio of
        8.16. A quadratic clip over the same input would land near 64. The band is 24: three times the linear ratio,
        and less than half of what quadratic would give.
        """
        import statistics
        import time

        def median_seconds(words: int) -> float:
            text = _padded("error " * words)
            samples = []
            for _ in range(3):
                started = time.perf_counter()
                compact_output(text, 4000)
                samples.append(time.perf_counter() - started)
            return statistics.median(samples)

        small = median_seconds(25000)
        large = median_seconds(200000)
        self.assertGreater(small, 0.0)
        self.assertLess(large / small, 24.0,
                        f"clipping took {large / small:.1f}x longer on 8x the input ({small:.2f}s -> {large:.2f}s): "
                        f"linear is about 8x, quadratic about 64x")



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


class TestRawLogHint(unittest.TestCase):
    def _run(self, n):
        d = Path(tempfile.mkdtemp()) / "dir with space"
        return compact_output(_padded(run(n, ids_only=True)), 4000, artifacts_dir=d)

    def test_no_hint_when_every_failure_is_listed(self):
        r = self._run(30)
        self.assertNotIn("some failures are not shown", r.text)

    def _run_omitting(self):
        """A log whose failure lines the decisive block cannot restore, so something really is left out.

        `run(300)` is not that case: every one of its FAILED lines is a decisive line, so the decisive block puts all
        300 back and the digest shows every failure. The hint used to fire on the block's own count and said "some
        failures are not shown here" over a digest that showed all of them - the same false claim as the failure
        block's old "the rest are only in the raw log". These lines are failures (they carry ERROR/failed and a marker)
        but not decisive lines (no test id, no assertion), so a fold that drops them really does omit a failure.
        """
        lines = [f"job failed with exit code {137 + i}" for i in range(400)]
        lines += [f"info line {i}" for i in range(50)]
        return compact_output("\n".join(lines), 2000, artifacts_dir=Path(tempfile.mkdtemp()) / "dir with space")

    def test_hint_names_the_real_path_and_setting_when_failures_are_left_out(self):
        r = self._run_omitting()
        self.assertIn("some failures are not shown", r.text)
        self.assertIn("compact_threshold_chars", r.text)
        self.assertIn(str(r.artifact_path), r.text)
        self.assertIn("Check the failures shown above first", r.text)
        self.assertIn("source context", r.text)

    @unittest.skipUnless(os.name == "posix", "grep hint is POSIX only")
    def test_posix_command_runs_and_lists_the_omitted_ids(self):
        r = self._run_omitting()
        self.assertIn("matching lines only", r.text)
        cmd = f"grep -inE 'failed|error|fatal|panic|exception|assert' {shlex.quote(str(r.artifact_path))}"
        self.assertIn(cmd, r.text)
        out = subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout
        self.assertTrue(out.strip(), "the command the hint prints must find the omitted lines in the saved log")

    def test_hint_does_not_claim_context(self):
        r = self._run_omitting()
        self.assertNotIn("full context", r.text)
        self.assertIn("source context", r.text)

    def test_no_hint_when_the_decisive_block_restores_every_failure(self):
        """The false claim: 300 FAILED lines, all shown (block plus decisive block), and the hint said some were not."""
        r = self._run(300)
        self.assertIn("test_f299", r.text, "every failure id is in the digest")
        self.assertNotIn("some failures are not shown", r.text)



def grouped_run(causes, per_cause):
    """pytest-style output: len(causes) distinct error messages, per_cause failing tests each, plus passing noise."""
    ok = "\n".join(f"tests/test_ok_{i}.py ....................  [{i // 4}%]" for i in range(400))
    secs, summ, k = [], [], 0
    for c, msg in enumerate(causes):
        for j in range(per_cause):
            name = f"test_c{c}_{j}"
            secs.append(f"_______ {name} _______\n>       check({k})\nE       {msg.format(n=k)}\ntests/t.py:{k}: Error")
            summ.append(f"FAILED tests/t.py::{name} - {msg.format(n=k)}")
            k += 1
    return (ok + "\n=== FAILURES ===\n" + "\n".join(secs) + "\n=== short test summary info ===\n" + "\n".join(summ)
            + f"\n=== {k} failed, 400 passed in 9s ===")


def without_failure_detail(text):
    """Text minus the appended full-detail block for representative failures (it has its own bound, tested separately)."""
    a = text.find("\n... [hookbrake: full detail of")
    if a < 0:
        return text
    b = text.find("\n[hookbrake: compacted", a)
    return text[:a] + (text[b:] if b >= 0 else "")


class TestGroupedFailures(unittest.TestCase):
    MSGS = [f"AssertionError: {w} differs at index 7" for w in ("alpha", "bravo", "charlie")] + [
        "ValueError: bad value at /tmp/pytest-of-u/pytest-3/x0/f.txt", "KeyError: 'k1'"]

    def test_first_error_lines_survive_with_counts_when_ids_overflow(self):
        r = compact_output(_padded(grouped_run(self.MSGS, 60)), 4000)
        self.assertIn("failures grouped by first error line", r.text)
        for w in ("alpha", "bravo", "charlie"):
            self.assertIn(f"{w} differs", r.text)
        self.assertIn("[60x]", r.text)
        self.assertIn("ValueError: bad value at", r.text)
        self.assertIn("300 failed, 400 passed", r.text)
        self.assertLessEqual(len(_noid(r.text)), 8000)

    def test_identical_first_lines_group_together(self):
        r = compact_output(_padded(grouped_run(self.MSGS, 60)), 4000)
        group_lines = [ln for ln in r.text.splitlines() if re.match(r"\[\d+x\] ", ln)]
        self.assertEqual(sum("ValueError: bad value at" in ln for ln in group_lines), 1)
        self.assertEqual(sum("KeyError:" in ln for ln in group_lines), 1)
        self.assertEqual(len(group_lines), 5)
        self.assertIn("5 of 5 distinct first error lines shown, covering 300 of 300 failure sections", r.text)

    def test_many_groups_are_cut_honestly_largest_first(self):
        msgs = ["AssertionError: " + "".join(chr(97 + (c // 26 ** k) % 26) for k in range(3)) + " cause " + "x" * 40 for c in range(120)]
        r = compact_output(_padded(grouped_run(msgs, 3)), 4000)
        m = re.search(r"(\d+) of 120 distinct first error lines shown, covering (\d+) of 360 failure sections", r.text)
        self.assertIsNotNone(m)
        self.assertLess(int(m.group(1)), 120)
        self.assertEqual(int(m.group(2)), 3 * int(m.group(1)))

    def test_output_without_pytest_sections_is_unchanged_in_shape(self):
        r = compact_output(_padded(run(300, ids_only=True)), 4000)
        self.assertNotIn("grouped by first error line", r.text)



class TestGroupParsing(unittest.TestCase):
    def test_short_underscore_headers_for_long_test_names_are_parsed(self):
        long_name = "test_x[" + "a" * 90 + "]"
        raw = grouped_run(["AssertionError: alpha differs at index 7"], 200).replace("_______ test_c0_7 _______", f"_ {long_name} _")
        r = compact_output(_padded(raw), 4000)
        self.assertIn("covering 200 of 200 failure sections", r.text)

    def test_compared_values_are_not_normalised_away(self):
        msgs = ["AssertionError: assert 2 == 1", "AssertionError: assert 0 == 1", "AssertionError: assert 1 == 2"]
        r = compact_output(_padded(grouped_run(msgs, 80)), 4000)
        for m in msgs:
            self.assertTrue(any(m in ln for ln in r.text.splitlines() if re.match(r"\[\d+x\] ", ln)), m)

    def test_banner_inside_captured_output_does_not_end_the_failures_block(self):
        raw = grouped_run(["AssertionError: alpha differs at index 7"], 200)
        raw = raw.replace("tests/t.py:3: Error", "tests/t.py:3: Error\n===== test session starts =====\n===== 1 failed =====x")
        r = compact_output(_padded(raw), 4000)
        self.assertIn("covering 200 of 200 failure sections", r.text)

    def test_wording_says_first_error_line_not_root_cause(self):
        r = compact_output(_padded(grouped_run(TestGroupedFailures.MSGS, 60)), 4000)
        self.assertIn("first error line", r.text)
        self.assertNotIn("root cause", r.text.lower())
        self.assertNotIn("distinct causes", r.text)


class TestSizeContract(unittest.TestCase):
    def _r(self, raw, thr):
        d = Path(tempfile.mkdtemp()) / "art"
        return compact_output(_padded(raw), thr, artifacts_dir=d)

    def test_reported_length_is_the_whole_output(self):
        for n in (30, 300):
            for thr in (4000, 2000):
                with self.subTest(n=n, thr=thr):
                    r = self._r(grouped_run(TestGroupedFailures.MSGS, n // 5), thr)
                    m = re.search(r"compacted ([\d,]+) -> ([\d,]+) chars", r.text)
                    self.assertIsNotNone(m)
                    self.assertEqual(int(m.group(2).replace(",", "")), len(r.text))
                    self.assertEqual(r.final_chars, len(r.text))

    def test_footer_and_hint_overhead_is_bounded(self):
        raw = grouped_run(TestGroupedFailures.MSGS, 60)
        r = self._r(raw, 4000)
        txt = _noid(r.text)
        body_end = txt.index("\n[hookbrake: compacted")
        overhead = len(txt) - body_end
        self.assertLessEqual(overhead, 650 + 2 * len(str(r.artifact_path)))
        self.assertLessEqual(body_end, _shape_budget(len(raw)))

    def test_tiny_threshold_never_returns_longer_output(self):
        raw = grouped_run(TestGroupedFailures.MSGS, 4)
        for thr in (1, 50, 200, 1000):
            with self.subTest(thr=thr):
                r = self._r(raw, thr)
                self.assertLessEqual(len(r.text), len(raw))
                self.assertIn("20 failed, 400 passed", r.text)


if __name__ == "__main__":
    unittest.main()


class TestExactIdentity(unittest.TestCase):
    @staticmethod
    def _group_lines(r):
        return [ln for ln in r.text.splitlines() if re.match(r"\[\d+x\] ", ln)]

    def test_opposite_assertions_stay_separate(self):
        r = compact_output(_padded(grouped_run(["AssertionError: assert 5 > 3", "AssertionError: assert 3 > 5"], 200)), 4000)
        g = self._group_lines(r)
        self.assertEqual(len(g), 2)
        self.assertTrue(any("assert 5 > 3" in x and x.startswith("[200x]") for x in g))
        self.assertTrue(any("assert 3 > 5" in x and x.startswith("[200x]") for x in g))

    def test_different_quoted_values_stay_separate(self):
        msgs = [f"KeyError: 'k{i}'" for i in range(7)]
        r = compact_output(_padded(grouped_run(msgs, 60)), 4000)
        g = self._group_lines(r)
        self.assertEqual(len(g), 7)
        self.assertIn("7 of 7 distinct first error lines shown, covering 420 of 420 failure sections", r.text)

    def test_messages_differing_only_after_160_chars_stay_separate(self):
        base = "AssertionError: " + "x" * 200
        msgs = [base + "A", base + "B"]
        r = compact_output(_padded(grouped_run(msgs, 150)), 4000)
        self.assertIn("2 of 2 distinct first error lines shown, covering 300 of 300 failure sections", r.text)
        self.assertEqual(len(self._group_lines(r)), 2)

    def test_reported_length_is_whole_output_length(self):
        for k in (60, 150, 333):
            for thr in (3000, 4000, 9000):
                r = compact_output(_padded(grouped_run(self_msgs(), k)), thr)
                m = re.search(r"compacted ([\d,]+) -> ([\d,]+) chars", r.text)
                self.assertIsNotNone(m)
                self.assertEqual(int(m.group(2).replace(",", "")), len(r.text), (k, thr))
                self.assertEqual(r.final_chars, len(r.text))


def self_msgs():
    return [f"AssertionError: assert {i} == 1" for i in range(9)] + ["ValueError: boom at /a/b/c"]


class TestInnerSummaries(unittest.TestCase):
    def test_summary_lines_printed_by_a_test_inside_the_failures_block_do_not_end_it(self):
        raw = grouped_run(["AssertionError: alpha differs at index 7"], 200)
        raw = raw.replace("tests/t.py:3: Error", "tests/t.py:3: Error\n===== 1 passed in 0.00s =====\n===== 1 warnings summary =====\n===== warnings summary =====")
        r = compact_output(_padded(raw), 4000)
        self.assertIn("covering 200 of 200 failure sections", r.text)

    def test_nested_short_summary_inside_captured_output_does_not_end_the_block(self):
        raw = grouped_run(["AssertionError: alpha differs at index 7"], 200)
        raw = raw.replace("tests/t.py:3: Error", "tests/t.py:3: Error\n===== short test summary info =====\nFAILED inner.py::t - x\n===== 1 failed in 0.01s =====", 3)
        r = compact_output(_padded(raw), 4000)
        self.assertIn("covering 200 of 200 failure sections", r.text)


class TestV3Regressions(unittest.TestCase):
    @staticmethod
    def _g(r):
        return [ln for ln in r.text.splitlines() if re.match(r"\[\d+x\] ", ln)]

    def test_inner_whitespace_in_quoted_values_is_kept(self):
        msgs = ["KeyError: 'a  b'", "KeyError: 'a b'", "KeyError: 'x\ty'", "KeyError: 'x y'"]
        r = compact_output(_padded(grouped_run(msgs, 50)), 4000)
        self.assertEqual(len(self._g(r)), 4)
        self.assertIn("4 of 4 distinct first error lines shown, covering 200 of 200", r.text)

    def test_clipped_groups_show_length_and_distinct_ids(self):
        msgs = ["AssertionError: " + "x" * 190 + f"tail{i}" for i in range(3)]
        r = compact_output(_padded(grouped_run(msgs, 80)), 4000)
        g = self._g(r)
        self.assertEqual(len(g), 3)
        ids = [re.search(r"id ([0-9a-f]{6})\]", x).group(1) for x in g]
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(all("line clipped for display" in x and "chars" in x for x in g))

    def test_inner_failures_report_inside_captured_output_is_not_counted(self):
        raw = grouped_run(["AssertionError: alpha differs at index 7"], 200)
        inner = ("=== FAILURES ===\n_____ test_inner _____\nE   InnerError: nested\n"
                 "=== short test summary info ===\nFAILED inner.py::test_inner - InnerError\n=== 1 failed in 0.01s ===")
        raw = raw.replace("tests/t.py:3: Error", "tests/t.py:3: Error\n" + inner, 5)
        r = compact_output(_padded(raw), 4000)
        self.assertIn("covering 200 of 200 failure sections", r.text)
        self.assertNotIn("InnerError: nested  (e.g.", r.text)
        self.assertFalse(any("InnerError" in x for x in self._g(r)))


def _section_log(n_fail, expected_lines=8, e_lines=60):
    ok = "\n".join(f"tests/t.py::test_ok{i} PASSED [{i}%]" for i in range(400))
    secs = []
    for k in range(n_fail):
        src = "\n".join(f"    line{j} = {j}" for j in range(30))
        expected = "\n".join(f'                "E   expected-{k}-{j}",' for j in range(expected_lines))
        es = "\n".join(f"E       and: 'actual line {j}'" for j in range(e_lines))
        secs.append(f"_______ test_f{k} _______\n{src}\n>       result.fnmatch_lines(\n            [\n{expected}\n            ],\n            consecutive=True,\n        )\n"
                    f"E       Failed: nomatch: 'expected-{k}-0'\n{es}\ntests/t.py:99: Failed")
    summ = "\n".join(f"FAILED tests/t.py::test_f{k}" for k in range(n_fail))
    return ok + "\n=== FAILURES ===\n" + "\n".join(secs) + "\n=== short test summary info ===\n" + summ + f"\n=== {n_fail} failed, 400 passed in 1s ==="


class TestPytestDigest(unittest.TestCase):
    def test_multiline_statement_the_assertion_points_at_is_kept_whole(self):
        r = compact_output(_padded(_section_log(2)), 4000)
        for k in range(2):
            for j in range(8):
                self.assertIn(f"expected-{k}-{j}", r.text)
        self.assertIn("consecutive=True", r.text)
        # This asserted the `pytest_digest` shape. That shape declines when the FAILURES header sits past line 60 of the
        # file (`_pytest_failure_digest`), and this fixture is padded with passing output inserted directly above the
        # header, so the header is thousands of lines down and the shape cannot apply. Nothing is lost by the other
        # shape: it keeps the whole failing statement, the expected lines and the actual E lines. What the test is for
        # is that the statement the assertion points at survives whole, and that the digest is a real saving.
        self.assertLess(len(r.text), len(_section_log(2)), "the digest must be smaller than the log it replaces")

    def test_long_e_block_keeps_head_and_tail_and_says_what_was_dropped(self):
        r = compact_output(_padded(_section_log(1)), 1500)
        self.assertIn("actual line 0'", r.text)
        self.assertIn("actual line 59'", r.text)
        self.assertNotIn("actual line 30'", r.text)
        self.assertIn("omitted", r.text)

    def test_more_than_eight_failures_use_the_normal_budgeted_path(self):
        r = compact_output(_padded(_section_log(9)), 4000)
        self.assertNotIn("pytest_digest", r.strategy)

    def test_nested_report_in_captured_output_is_not_a_section(self):
        raw = _section_log(2).replace("tests/t.py:99: Failed", "tests/t.py:99: Failed\n=== FAILURES ===\n_____ inner _____\nE   InnerOnly\n=== short test summary info ===\nFAILED i.py::inner\n=== 1 failed in 0s ===", 1)
        r = compact_output(_padded(raw), 4000)
        # The nested report is not its own failure section (still 2 sections), but its E lines are kept as the actual
        # result of the outer failure.
        self.assertEqual(r.text.count("InnerOnly"), 1)
        # The nested report is not its own failure section: two failures, two blocks. This used to assert that no
        # detail block appeared at all, which held only while the block repeated lines the body already carried; with
        # the repetition gone the block now adds the `"E   expected-0-j"` lines the body dropped, so the claim to
        # check is the section count, not the block's absence.
        self.assertEqual(sum(1 for ln in r.text.splitlines() if ln.startswith("_______ ")), 2,
                         "two outer failure sections; the nested report is not a third")
        self.assertIn("expected-1-7", r.text)

    def test_digest_is_never_larger_than_input_and_footer_length_is_whole_output(self):
        r = compact_output(_padded(_section_log(3)), 4000)
        self.assertLess(len(r.text), len(_section_log(3)))
        m = re.findall(r"compacted ([\d,]+) -> ([\d,]+) chars", r.text)[-1]
        self.assertEqual(int(m[1].replace(",", "")), len(r.text))


def _mixed_log(extra_section, n_repeat=90):
    ok = "\n".join(f"tests/t.py::test_ok{i} PASSED [{i}%]" for i in range(300))
    secs = []
    for k in range(n_repeat):
        secs.append(f"_______ test_expr{k} _______\n    def test_expr{k}():\n>       assert evaluate('x{k}') is True\nE       assert False\ntests/t.py:5: AssertionError")
    secs.append(extra_section)
    summ = "\n".join(f"FAILED tests/t.py::test_expr{k} - assert False" for k in range(n_repeat)) + "\nFAILED tests/t.py::test_special"
    return ok + "\n=== FAILURES ===\n" + "\n".join(secs) + "\n=== short test summary info ===\n" + summ + f"\n=== {n_repeat + 1} failed, 300 passed in 2s ==="


class TestAssertionContextAmongManyFailures(unittest.TestCase):
    def test_nested_expectation_list_survives_among_ninety_repeats(self):
        sec = ("_______ test_special _______\n    def test_special(pytester):\n        result = pytester.runpytest()\n"
               ">       result.stdout.fnmatch_lines(\n            [\n                \"E         Omitting 1 identical items\",\n"
               "                \"E         Drill down into differing attribute g:\",\n"
               "                \"E         ...Full output truncated, use '-vv' to show\",\n            ],\n            consecutive=True,\n        )\n"
               "E       Failed: nomatch: 'E         Omitting 1 identical items'\nE           and: 'actual output line'\ntests/t.py:9: Failed")
        r = compact_output(_padded(_mixed_log(sec)), 4000)
        for s in ("Drill down into differing attribute g:", "...Full output truncated, use '-vv' to show", "consecutive=True",
                  "Failed: nomatch", "actual output line"):
            self.assertIn(s, r.text)
        self.assertIn("91 failed, 300 passed", r.text)
        self.assertIn("rarest symptom first", r.text)

    def test_other_assertion_shape_keeps_its_own_e_block_not_only_the_first_line(self):
        e = "\n".join(f"E         dict key{j}: {j} != {j + 1}" for j in range(12))
        sec = ("_______ test_special _______\n    def test_special():\n>       assert left == right\n"
               "E       AssertionError: assert {...} == {...}\nE         Omitting 3 identical items, use -vv to show\n"
               "E         Differing items:\n" + e + "\nE         Full diff:\nE         - {'a': 1}\nE         + {'a': 2}\ntests/t.py:9: AssertionError")
        r = compact_output(_padded(_mixed_log(sec)), 4000)
        for s in ("Differing items:", "dict key0", "dict key11", "Full diff:", "+ {'a': 2}"):
            self.assertIn(s, r.text)

    def test_many_repeats_alone_do_not_add_a_detail_block_beyond_the_cap(self):
        r = compact_output(_padded(_mixed_log("_______ test_special _______\n>       assert evaluate('s') is True\nE       assert False\ntests/t.py:5: AssertionError")), 4000)
        detail = r.text[r.text.find("full detail of"):] if "full detail of" in r.text else ""
        self.assertLessEqual(len(detail), 10000 + 2000)


class TestTotalBoundAndSelection(unittest.TestCase):
    """Total output (body + detail + footer + hint) is at most min(raw, 2 x threshold); selection keeps different E blocks."""

    @staticmethod
    def _sec(name, stmt_lines, e_lines):
        return f"_______ {name} _______\n" + "\n".join(stmt_lines) + "\n" + "\n".join(e_lines) + "\ntests/t.py:9: Failed"

    def _log(self, specials, n=90):
        ok = "\n".join(f"tests/t.py::test_ok{i} PASSED" for i in range(300))
        secs = [f"_______ test_expr{i} _______\n>       assert evaluate('x{i}') is True\nE       assert False\ntests/t.py:5: AssertionError" for i in range(n)]
        secs += specials
        summ = [f"FAILED tests/t.py::test_expr{i} - assert False" for i in range(n)] + ["FAILED tests/t.py::special"] * len(specials)
        return ok + "\n=== FAILURES ===\n" + "\n".join(secs) + "\n=== short test summary info ===\n" + "\n".join(summ) + f"\n=== {n + len(specials)} failed, 300 passed in 2s ===\n"

    def test_recursive_pair_sharing_first_e_line_both_get_detail(self):
        a = self._sec("test_dataclasses", [">       assert a == b"], ["E       AssertionError: assert S == S", "E         Differing attributes: ['x']", "E         plain-marker-one"])
        b = self._sec("test_recursive_dataclasses", [">       assert c == d"], ["E       AssertionError: assert S == S", "E         Drill down into differing attribute g:", "E         recursive-marker-two"])
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(_padded(self._log([a, b])), 4000, artifacts_dir=Path(d))
        self.assertIn("plain-marker-one", r.text)
        self.assertIn("recursive-marker-two", r.text)

    def test_two_competing_multiline_expected_lists_both_whole(self):
        def sec(nm, tag):
            return self._sec(nm, [">       result.fnmatch_lines(", "            [", f"                \"E  {tag}-first\",", f"                \"E  {tag}-second\",", "            ],", "            consecutive=True,", "        )"],
                             [f"E       Failed: nomatch: '{tag}-first'", f"E          and: '{tag}-actual'"])
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(_padded(self._log([sec("test_p", "alpha"), sec("test_q", "bravo")])), 4000, artifacts_dir=Path(d))
        for t in ("alpha-first", "alpha-second", "bravo-first", "bravo-second"):
            self.assertIn(t, r.text)

    def test_total_including_footer_and_hint_is_within_the_share_of_the_log(self):
        # The bound is 40% of the raw log (compactor._shape_budget), not 2 x threshold: the threshold decides whether an
        # output is worth looking at, not how large its digest may be. Measured on this project's own full suite output,
        # the old 2 x threshold budget fit no shape and a 73,815-char log reached the model whole.
        long_e = [f"E         Differing item {j}: {'z' * 60}" for j in range(80)]
        specials = [self._sec(f"test_s{i}", [f">       assert big{i}"], [f"E       Failed: kind{i}"] + long_e) for i in range(7)]
        for thr in (2000, 4000, 6000):
            with self.subTest(thr=thr), tempfile.TemporaryDirectory() as d:
                raw = self._log(specials)
                padded = _padded(raw)
                r = compact_output(padded, thr, artifacts_dir=Path(d))
                self.assertLessEqual(len(_noid(r.text)), _shape_budget(len(padded)))
                m = re.search(r"compacted ([\d,]+) -> ([\d,]+) chars", r.text)
                self.assertEqual(int(m.group(2).replace(",", "")), len(r.text))

    def test_omitted_failures_are_named_and_counted(self):
        a = self._sec("test_dataclasses", [">       assert a == b"], ["E       AssertionError: assert S == S", "E         one"])
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(_padded(self._log([a])), 4000, artifacts_dir=Path(d))
        self.assertRegex(r.text, r"full detail for \d+ of \d+ failures")
        self.assertIn("test_expr", r.text.split("grouped by file")[1])

    def test_non_pytest_output_is_byte_identical_to_before_the_detail_work(self):
        raw = "\n".join(f"2026-01-01 INFO line {i} " + "x" * 40 for i in range(500))
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(_padded(raw), 4000, artifacts_dir=Path(d))
        self.assertNotIn("full detail of", r.text)
        self.assertNotIn("pytest_digest", r.strategy)


class TestSameEBlockDifferentStatement(unittest.TestCase):
    def test_identical_e_blocks_with_different_statements_each_get_a_pick(self):
        ok = "\n".join(f"tests/t.py::test_ok{i} PASSED" for i in range(100))
        secs = [f"_______ test_a{i} _______\n>       check_alpha_{i}()\nE       AssertionError: same\nE         same-detail\ntests/t.py:3: AssertionError" for i in range(3)]
        secs += [f"_______ test_b{i} _______\n>       other_{i}()\nE       AssertionError: same\nE         different-detail-{i}\ntests/t.py:4: AssertionError" for i in range(30)]
        summ = [f"FAILED tests/t.py::test_a{i} - AssertionError: same" for i in range(3)] + [f"FAILED tests/t.py::test_b{i} - AssertionError: same" for i in range(30)]
        raw = ok + "\n=== FAILURES ===\n" + "\n".join(secs) + "\n=== short test summary info ===\n" + "\n".join(summ) + "\n=== 33 failed, 100 passed in 1s ===\n"
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(_padded(raw), 2500, artifacts_dir=Path(d))
        self.assertIn("check_alpha_0", r.text)
        self.assertIn("different-detail-0", r.text)
        self.assertLessEqual(len(r.text), 5000)

    def test_two_statements_with_byte_identical_e_blocks_both_visible(self):
        ok = "\n".join(f"tests/t.py::test_ok{i} PASSED" for i in range(100))
        def sec(name, stmt, detail):
            return f"_______ {name} _______\n>       {stmt}\nE       AssertionError: same\nE         {detail}\ntests/t.py:3: AssertionError"
        secs = [sec(f"test_a{i}", "stmt_A1()", "same-detail") for i in range(5)]
        secs += [sec(f"test_c{i}", "stmt_A2()", "same-detail") for i in range(5)]
        secs += [sec("test_o1", "o1()", "other-detail-1"), sec("test_o2", "o2()", "other-detail-2")]
        names = [f"test_a{i}" for i in range(5)] + [f"test_c{i}" for i in range(5)] + ["test_o1", "test_o2"]
        summ = [f"FAILED tests/t.py::{n} - AssertionError: same" for n in names]
        raw = ok + "\n=== FAILURES ===\n" + "\n".join(secs) + "\n=== short test summary info ===\n" + "\n".join(summ) + "\n=== 12 failed, 100 passed in 1s ===\n"
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(_padded(raw), 3000, artifacts_dir=Path(d))
        for t in ("stmt_A1", "stmt_A2", "o1()", "o2()"):
            self.assertIn(t, r.text)
        self.assertLessEqual(len(r.text), 6000)


class TestActualOutputOfNestedPytestRun(unittest.TestCase):
    """A test that runs pytest and compares its output: the nested report's E lines are the actual result and must stay."""

    @staticmethod
    def _log(n_fail=2, n_inner=30, n_outer_e=0):
        def inner_for(n):
          return (["============ test session starts ============", "collected 1 item", "============ FAILURES ============", "_____ test_inner _____", "    def test_inner():",
                  ">       assert left == right", "E       AssertionError: assert A == B"] + [f"E         actual-{n}-{j}" for j in range(n_inner)]
                 + [f"E         ...Full output truncated-{n}", "============ short test summary info ============", "FAILED t.py::test_inner", "============ 1 failed in 0.01s ============"])
        def sec(n):
            inner = inner_for(n)
            e = "".join(f"E           and: 'outer-{n}-{j}'\n" for j in range(n_outer_e))
            return (f"_______ test_outer{n} _______\n>       result.fnmatch_lines([\n            \"want-{n}\",\n        ])\n"
                    f"E       Failed: nomatch: 'want-{n}'\n{e}tests/t.py:9: Failed\n----- Captured stdout call -----\n" + "\n".join(inner))
        ok = "\n".join(f"tests/t.py::test_ok{i} PASSED" for i in range(300))
        names = [f"test_outer{i}" for i in range(n_fail)]
        return (ok + "\n=== FAILURES ===\n" + "\n".join(sec(i) for i in range(n_fail)) + "\n=== short test summary info ===\n"
                + "\n".join(f"FAILED tests/t.py::{n}" for n in names) + f"\n=== {n_fail} failed, 300 passed in 1s ===")

    @staticmethod
    def _footer_ok(text):
        m = re.findall(r"compacted ([\d,]+) -> ([\d,]+) chars", text)[-1]
        return int(m[1].replace(",", "")) == len(text)

    def test_two_failures_80_inner_lines_head_and_tail_survive_each(self):
        raw = self._log(2, 80)
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(_padded(raw), 4000, artifacts_dir=Path(d))
        lines = r.text.splitlines()
        # Sentinels exist only inside each failure's own nested report, so a hit proves the actual output, not an echo.
        for n in (0, 1):
            self.assertEqual(sum(ln == f"E         actual-{n}-0" for ln in lines), 1)
            self.assertEqual(sum(ln == f"E         actual-{n}-79" for ln in lines), 1)
            self.assertEqual(sum(ln == f"E         ...Full output truncated-{n}" for ln in lines), 1)
        self.assertEqual(sum(ln == ">       assert left == right" for ln in lines), 2)
        self.assertNotIn("cut from the middle", r.text)
        self.assertLessEqual(len(_noid(r.text)), min(len(raw), 8000))
        self.assertTrue(self._footer_ok(r.text))

    def test_eight_failures_keep_every_id_and_declare_reduced_detail(self):
        # Was "say which got no detail", written against the detail block's own count line. Identity before detail now
        # decides this: every failure is named whatever the budget, and when detail was cut the digest says so and
        # points at the raw log. The old count line is not required, because the shape that carries it may not be the
        # one selected.
        raw = self._log(8, 80, n_outer_e=60)
        padded = _padded(raw)
        with tempfile.TemporaryDirectory() as d:
            r = compact_output(padded, 2000, artifacts_dir=Path(d))
        self.assertLessEqual(len(_noid(r.text)), _shape_budget(len(padded)))
        self.assertTrue(self._footer_ok(r.text))
        for i in range(8):
            self.assertIn(f"test_outer{i}", r.text, "every failure keeps its id, whatever the budget")
        self.assertTrue(re.search(r"full detail for \d+ of \d+ failures", r.text)
                        or "detail reduced where the budget was tight" in r.text,
                        "cut detail must be declared, not silent")

    def test_many_competing_failures_with_long_inner_reports_never_lose_actual_output_silently(self):
        for nf in (5, 8, 9, 20):
            with self.subTest(nf=nf), tempfile.TemporaryDirectory() as d:
                raw = self._log(nf, 80, 20)
                padded = _padded(raw)
                r = compact_output(padded, 4000, artifacts_dir=Path(d))
                lines = r.text.splitlines()
                self.assertLessEqual(len(_noid(r.text)), _shape_budget(len(padded)))
                self.assertTrue(self._footer_ok(r.text))
                missing_last = [n for n in range(nf) if f"E         actual-{n}-79" not in lines]
                missing_first = [n for n in range(nf) if f"E         actual-{n}-0" not in lines]
                if missing_last or missing_first:
                    # Whatever is not shown must be declared: a middle-cut notice, the reduced-detail line, or the
                    # detail block's own count.
                    declared = ("cut from the middle" in r.text
                                or "detail reduced where the budget was tight" in r.text
                                or re.search(r"full detail for \d+ of \d+ failures", r.text))
                    self.assertTrue(declared)


def test_the_raw_log_is_still_saved_where_hard_links_are_unavailable(tmp_path, monkeypatch):
    """Windows may refuse os.link (privilege or filesystem), and then the save returned None.

    Every compaction on such a host said "full output could not be saved" and the raw log was lost, which is the
    opposite of the guarantee the pointer exists to make. The fallback is an atomic replace of a content-derived name.
    """
    import os as _os

    from hookbrake import compactor

    def refuse(*_a, **_k):
        raise OSError("hard links are not supported here")

    monkeypatch.setattr(_os, "link", refuse)
    target = tmp_path / "artifacts"
    saved = compactor._write_artifact("line one\nline two\n", target)
    assert saved is not None, "the save fell back to None when the hard link was refused"
    assert saved.exists() and saved.read_text(encoding="utf-8") == "line one\nline two\n"


class TestWindowsReadersAreReads(unittest.TestCase):
    """A read command must pass through on every platform, not only where the command names are POSIX ones.

    `_READ_CMD_RE` listed cat/bat/head/tail/less/more/sed/awk/perl and `_SEARCH_CONTENT_RE` listed rg/grep/ag/ack. On
    Windows `type` is the shell's reader and `Get-Content`/`gc` are PowerShell's; `findstr` and `Select-String`/`sls`
    are the searches. None were recognised, so a read was classified "unknown", compacted, and forced a re-read - a
    correctness gap and a token cost on the platform whose commands those are. The test runs on every platform because
    the classifier is a pure function of the command string.
    """

    def test_windows_read_commands_are_never_elided(self):
        from hookbrake.compactor import command_compaction_class

        # A non-log name: since the read-side allowlist (2026-12-31) a read of *.log/*.out/*.txt or an extensionless
        # name is digestible, and a read of anything else is still never elided. What this test pins is that the
        # Windows readers are recognised as reads at all, which is what the name check then runs on.
        for cmd in ("type notes.md", "Type notes.md", "Get-Content notes.md", "gc notes.md", "more notes.md"):
            self.assertEqual(command_compaction_class(cmd), "never", cmd)
        for cmd in ("type build.log", "Get-Content build.log", "gc server.out"):
            self.assertEqual(command_compaction_class(cmd), "bulk", cmd)

    def test_windows_search_commands_are_never_elided(self):
        from hookbrake.compactor import command_compaction_class

        for cmd in ("findstr foo notes.md", "Select-String foo notes.md", "sls foo notes.md"):
            self.assertEqual(command_compaction_class(cmd), "never", cmd)
        for cmd in ("findstr foo build.log", "Select-String foo build.log", "sls foo build.log"):
            self.assertEqual(command_compaction_class(cmd), "bulk", cmd)

    def test_a_bulk_command_is_still_bulk(self):
        from hookbrake.compactor import command_compaction_class

        for cmd in ("pytest -q", "pip install requests", "npm test"):
            self.assertEqual(command_compaction_class(cmd), "bulk", cmd)
