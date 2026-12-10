"""The per-output profit gate: the counted-run cost model, and both sides of its decision."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")
sys.path.insert(0, SRC)

from hookbrake.profit import (  # noqa: E402
    gate,
    predict_cost_ratio,
    predict_token_ratio,
    x_factor,
)


class TestTheModel(unittest.TestCase):
    def test_calibration_points_match_the_cost_doc(self):
        # The doc's own worked values: X = 0.05 -> 0.947, 0.10 -> 0.917, 0.15 -> 0.889.
        self.assertAlmostEqual(predict_token_ratio(0.05), 0.947, places=3)
        self.assertAlmostEqual(predict_token_ratio(0.10), 0.917, places=3)
        self.assertAlmostEqual(predict_token_ratio(0.15), 0.889, delta=0.001)

    def test_x_is_the_share_of_the_run_the_saved_chars_would_be_billed_in(self):
        # 4,000 chars saved is 1,000 tokens, re-billed twice, in a 100,000-token run.
        self.assertAlmostEqual(x_factor(14000, 10000, 1, 100000), 0.02, places=6)
        # No run total to divide by: no modelled share, so no claimed saving.
        self.assertEqual(x_factor(14000, 10000, 1, 0), 0.0)

    def test_cost_ratio_carries_the_measured_leverage(self):
        self.assertAlmostEqual(predict_cost_ratio(0.90), 1.0 - 0.10 * 1.6, places=6)


class TestBothSidesOfTheGate(unittest.TestCase):
    def test_a_large_output_in_a_small_run_compacts(self):
        # 13,483 chars down to 9,000 in a 120k-token run: X is big enough that the saving is real.
        d = gate(13483, 9000, 1, 120000)
        self.assertTrue(d.compact, d.reason)
        self.assertLessEqual(d.cost_ratio, 0.95)

    def test_a_small_output_passes_through(self):
        d = gate(5500, 4000, 1, 120000)
        self.assertFalse(d.compact, d.reason)
        self.assertGreater(d.cost_ratio, 0.95)

    def test_a_big_output_read_once_in_a_huge_run_passes_through(self):
        # jsbf in the appendix: 48,845 chars read once, so the saved tokens are a sliver of the run.
        d = gate(48845, 20000, 0, 1000000)
        self.assertFalse(d.compact, d.reason)

    def test_no_shrink_is_never_a_saving(self):
        d = gate(9000, 9000, 3, 100000)
        self.assertFalse(d.compact)
        self.assertEqual(d.cost_ratio, 1.0)

    def test_the_bar_is_configurable(self):
        self.assertTrue(gate(13483, 9000, 1, 120000, min_saving_pct=99).compact)
        self.assertFalse(gate(13483, 9000, 1, 120000, min_saving_pct=50).compact)


class TestGateInTheProduct(unittest.TestCase):
    """Off by default, and when on it decides the wrap path's compaction."""

    def _run(self, code: str, home: str, work: str, env_extra=None):
        gen = Path(work) / "gen.py"
        gen.write_text(code, encoding="utf-8")
        cmdfile = Path(work) / "cmd.sh"
        cmdfile.write_text(f"{sys.executable} {gen}\n", encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=home)
        env.pop("HOOKBRAKE_PROFIT_GATE", None)
        env.update(env_extra or {})
        return subprocess.run(
            [sys.executable, "-c", "import sys; from hookbrake.cli import main; sys.exit(main())",
             "wrap", "--cmd-file", str(cmdfile)],
            capture_output=True, text=True, env=env, timeout=90,
        )

    # A pytest-shaped log: test-runner content is never passed through by the v2 command rule, so the
    # gate is the only thing deciding here.
    CODE = ("import sys\n"
            "n = 60\n"
            "lines = []\n"
            "for i in range(n):\n"
            "    lines.append('FAILED tests/test_x.py::test_%d - AssertionError: assert %d == %d' % (i, i, i + 1))\n"
            "    lines += ['  ordinary passing context line %d-%d with some build noise here' % (i, k) for k in range(6)]\n"
            "lines.append('=== %d failed, 500 passed in 12.3s ===' % n)\n"
            "sys.stdout.write('\\n'.join(lines))\n")

    def test_off_by_default_the_threshold_rule_still_decides(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = self._run(self.CODE, home, work)
            self.assertEqual(p.returncode, 0, p.stderr[:400])
            self.assertIn("hookbrake: compacted", p.stdout)

    def test_gate_on_with_a_tiny_run_passes_the_output_through(self):
        # Same output, but a run token total so large that the saved chars are a sliver of it.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = self._run(self.CODE, home, work, {"HOOKBRAKE_PROFIT_GATE": "1",
                                                 "HOOKBRAKE_PROFIT_GATE_RUN_TOKENS": "50000000"})
            self.assertEqual(p.returncode, 0, p.stderr[:400])
            self.assertNotIn("hookbrake: compacted", p.stdout)
            self.assertIn("FAILED tests/test_x.py::test_59", p.stdout)

    def test_gate_on_with_a_small_run_still_compacts(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = self._run(self.CODE, home, work, {"HOOKBRAKE_PROFIT_GATE": "1",
                                                 "HOOKBRAKE_PROFIT_GATE_RUN_TOKENS": "20000"})
            self.assertEqual(p.returncode, 0, p.stderr[:400])
            self.assertIn("hookbrake: compacted", p.stdout)


if __name__ == "__main__":
    unittest.main()
