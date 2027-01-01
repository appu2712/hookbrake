"""The failure-list view split the candidate lines into test ids and other lines with a set rebuilt for every line
(quadratic on logs with tens of thousands of distinct failure lines). The set is built once. Output is unchanged."""
import time
import unittest

from hookbrake.compactor import compact_output


class TestFailureListLinear(unittest.TestCase):
    def test_many_failure_lines_stay_fast_and_keep_ends(self):
        text = "\n".join("FAILED tests/test_a.py::test_%d - AssertionError" % i for i in range(40000))
        t = time.time()
        res = compact_output(text)
        self.assertLess(time.time() - t, 5)
        self.assertIn("FAILED tests/test_a.py::test_0 ", res.text)
        self.assertIn("test_39999", res.text)
        # v3f: 40,000 failure lines are 40,000 decisive lines, so the digest plus its decisive block reaches
        # the ratio guard and the output comes back untouched; the ends are then trivially both present.
        if res.was_compacted:
            self.assertIn("lines that look like failures", res.text)
        else:
            # The pass-through can be for either reason now: the decisive block over its ratio, or the id list not
            # fitting its own cap. Both mean the same thing to the reader - the log came back whole.
            self.assertIn(res.strategy, ("decisive_ratio_passthrough", "passthrough-ids-do-not-fit"))

    def test_ids_and_other_failure_lines_both_listed(self):
        lines = ["FAILED tests/test_a.py::test_%d" % i for i in range(300)] + ["error: bad thing %d" % i for i in range(300)]
        res = compact_output("\n".join(lines * 3), threshold_chars=2000)
        self.assertIn("lines that look like failures", res.text)
        self.assertIn("FAILED tests/test_a.py::test_", res.text)
        self.assertIn("error: bad thing", res.text)


if __name__ == "__main__":
    unittest.main()
