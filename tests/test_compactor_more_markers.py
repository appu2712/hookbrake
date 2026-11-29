"""Failure phrases that carry no word like error or failed: they used to be cut from the middle of a long log."""
import unittest

from hookbrake.compactor import compact_output

pad = lambda n: "\n".join(f"{i} step processed id={i * 7919 % 100003} ok" for i in range(n))


class TestMoreMarkers(unittest.TestCase):
    def test_phrases_kept(self):
        for msg in (
            "No such file or directory: 'config.yaml'",
            "HTTP 401 Unauthorized for url https://api.example/v1",
            "HTTP 403 Forbidden",
            "connection reset by peer",
            "SSL certificate problem: self signed certificate",
            "disk quota exceeded",
            "Unhandled promise rejection",
            "container OOMKilled",
            "Out of memory: process 4242",
        ):
            with self.subTest(msg=msg):
                r = compact_output(pad(1500) + "\n" + msg + "\n" + pad(1500), 4000)
                self.assertIn(msg, r.text)

    def test_pass_lines_with_those_words_still_compacted(self):
        text = "\n".join(f"tests/t.py::test_unauthorized_user_{i} PASSED" for i in range(2000)) + "\n2000 passed in 9s"
        r = compact_output(text, 4000)
        self.assertIn("2000 passed", r.text)
        self.assertLess(len(r.text), 4300)


class TestWeakPhrasesNeverDisplace(unittest.TestCase):
    REAL = [
        "ERROR: migration failed (REALFAIL-1)",
        "Traceback (most recent call last):\n  File \"a.py\", line 9, in <module>\nValueError: bad config REALFAIL-2",
        "FAILED tests/test_x.py::test_real - assert 1 == 2 (REALFAIL-3)",
    ]

    def test_benign_weak_lines_do_not_push_out_failures(self):
        for mk in (
            lambda i: f"GET /private/{i} 403 Forbidden",
            lambda i: f"DEBUG req {i} -> 401 Unauthorized (expected by test)",
            lambda i: f"INFO probe {i}: no such file, using defaults",
        ):
            for n in (50, 500, 3000):
                lines = [mk(i) for i in range(n)]
                text = "\n".join(lines[: n // 2] + self.REAL + lines[n // 2 :])
                out = compact_output(text, 4000).text
                for k in (1, 2, 3):
                    with self.subTest(n=n, k=k):
                        self.assertIn(f"REALFAIL-{k}", out)

    def test_benign_weak_lines_do_not_push_out_warnings(self):
        warn = "WARNING: disk almost full REALWARN-1"
        lines = [f"INFO probe {i}: no such file, using defaults" for i in range(3000)]
        text = "\n".join(lines[:1500] + [warn] + lines[1500:])
        self.assertIn("REALWARN-1", compact_output(text, 4000).text)


class TestWarningsWithWeakPhrasesKeepOldTier(unittest.TestCase):
    def test_weak_phrase_warnings_at_both_ends_of_a_warning_flood_are_kept(self):
        # The warning tier picks from both ends of the warning list first. A warning that also holds a weak phrase
        # must stay in that tier (it was kept before the weak set existed), not drop below the plain warnings.
        first = "WARNING: file forbidden by policy REALWARN-A"
        last = "DeprecationWarning: unhandled legacy call REALWARN-B"
        plain = [f"WARNING: plain deprecated call {i} (module m{i}.py, line {i * 3}) padding padding" for i in range(400)]
        lines = [f"{i} step ok" for i in range(3000)]
        lines[5] = first
        for i, p in enumerate(plain):
            lines[10 + i * 7] = p
        lines[2900] = last
        out = compact_output("\n".join(lines), 4000).text
        self.assertIn("REALWARN-A", out)
        self.assertIn("REALWARN-B", out)

    def test_line_that_is_warning_and_weak_is_handled_once_as_warning(self):
        import hookbrake.compactor as c

        ln = "WARNING: file forbidden by policy"
        self.assertTrue(c._line_is_warning(ln) and c._line_is_weak(ln))


if __name__ == "__main__":
    unittest.main()
