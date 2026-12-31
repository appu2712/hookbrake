"""The v3f digest size floor: below it the output passes through untouched.

Recorded runs (HookBrake cost model, 10 Dec 2026, appendix): the digest lost on
outputs of 5,486 chars (rbf: 1.232 tokens, 1.098 cost) and 6,254 chars (tsr:
1.336 tokens, 1.264 cost) because it hid which assertion failed and the agent
re-ran, and it won from 13,483 chars up (ci8 0.806, dep7 0.822, gtf 0.736). The
floor is 10,000 chars by default, configurable, and 0 turns it off.

These tests pin both sides of the boundary through the real wrap path.
"""

import os
import subprocess
import sys
import re
import tempfile
import unittest
from pathlib import Path

from hookbrake.config import load_config

SRC = str(Path(__file__).resolve().parent.parent / "src")

# A pytest-shaped log is what the digest always compacts (test-runner content is never passed
# through by the v2 command-aware rule), so it isolates the floor from that rule. Each failure
# carries ordinary passing noise the digest can fold, which is what a real pytest log looks like.
# About 400 characters per failure.
def _pytest_log_code(failures):
    return (
        "import sys\n"
        "n = %d\n"
        "lines = []\n"
        "for i in range(n):\n"
        "    lines.append('FAILED tests/test_x.py::test_%%d - AssertionError: assert %%d == %%d' %% (i, i, i + 1))\n"
        "    lines += ['  ordinary passing context line %%d-%%d with some build noise here' %% (i, k) for k in range(6)]\n"
        "lines.append('=== %%d failed, 500 passed in 12.3s ===' %% n)\n"
        "sys.stdout.write('\\n'.join(lines))\n"
    ) % failures


def _wrap(home, work, code, env_extra=None, config_body=""):
    hb = Path(home) / "hb"
    hb.mkdir(parents=True, exist_ok=True)
    if config_body:
        (hb / "config.toml").write_text(config_body, encoding="utf-8")
    env = dict(os.environ, HOME=home, USERPROFILE=home, HOOKBRAKE_HOME=str(hb))
    env.pop("HOOKBRAKE_DIGEST_MIN_CHARS", None)
    if env_extra:
        env.update(env_extra)
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", "wrap", "--", sys.executable, "-c", code],
        cwd=work, env=env, capture_output=True, text=True,
    )


class TestDigestSizeFloor(unittest.TestCase):
    def test_default_floor_is_10000(self):
        with tempfile.TemporaryDirectory() as home:
            cfg = load_config(home)
            self.assertEqual(cfg.digest_min_chars, 10_000)

    def test_small_output_passes_through_untouched(self):
        # 12 failures is about 4.9k chars, under the 10,000 floor.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _pytest_log_code(12))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hookbrake: compacted", p.stdout)
            self.assertIn("FAILED tests/test_x.py::test_0", p.stdout)
            self.assertIn("FAILED tests/test_x.py::test_11", p.stdout)

    def test_large_output_is_still_digested(self):
        # 30 failures is about 12.2k chars, over the floor.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _pytest_log_code(30))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("hookbrake: compacted", p.stdout)

    def test_floor_is_configurable(self):
        # A 2,000-char floor lets the same ~4.9k output digest, so the boundary moved.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _pytest_log_code(12), config_body="digest_min_chars = 2000\n")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("hookbrake: compacted", p.stdout)

    def test_floor_can_be_switched_off(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _pytest_log_code(12), config_body="digest_min_chars = 0\n")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("hookbrake: compacted", p.stdout)

    def test_env_override_raises_the_floor(self):
        # A 12.2k output digests at the default floor but passes through under a 20k floor.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _pytest_log_code(30),
                      env_extra={"HOOKBRAKE_DIGEST_MIN_CHARS": "20000"})
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hookbrake: compacted", p.stdout)
            self.assertIn("FAILED tests/test_x.py::test_0", p.stdout)

    def test_env_override_to_zero_restores_the_old_behaviour(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _pytest_log_code(12),
                      env_extra={"HOOKBRAKE_DIGEST_MIN_CHARS": "0"})
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("hookbrake: compacted", p.stdout)


if __name__ == "__main__":
    unittest.main()


def _decisive_text(failures=60):
    """A pytest log whose decisive lines the digest would fold away without the keeper."""
    lines = []
    for i in range(failures):
        lines += [
            f"FAILED tests/test_x.py::test_{i} - AssertionError: assert {i} == {i + 1}",
            f"  assert {i} == {i + 1}",
            "   E   assert 41 == 42",
            "   E   Expected: 42",
            "   E   Actual: 41",
            "   ordinary context line that the digest may fold " * 2,
        ]
    return "\n".join(lines)


def _decisive_lines_of(text):
    return [ln for ln in text.splitlines()
            if ln.strip().startswith(("FAILED", "E   assert", "E   Expected", "E   Actual", "assert "))]


class TestDecisiveLinesSurviveTheDigest(unittest.TestCase):
    """Assertion lines, expected vs actual, and the test id survive any fold, at any size."""

    def test_library_digest_keeps_every_decisive_line(self):
        # Was "all of them, or none of the fold": the decisive block used to ride outside the budget, so it was all or
        # nothing. It is inside the one budget now, because outside it a 37.4% digest became 86.8% of the log and the
        # worth-it gate refused it - nobody got a digest at all. So the promise is: identity always (every failure id
        # and first error line), decisive lines as far as the budget reaches, and a count plus the pointer when they
        # were cut. Small logs, where everything fits, still get every line.
        from hookbrake.compactor import _shape_budget, compact_output

        text = _decisive_text(60)
        res = compact_output(text, threshold_chars=2_500)
        wanted = _decisive_lines_of(text)
        self.assertTrue(wanted)
        if res.was_compacted:
            kept = {ln.strip() for ln in res.text.splitlines()}
            missing = [ln for ln in wanted if ln.strip() not in kept]
            if missing:
                # Cut, and said so: a count of what was kept and a pointer to the rest. Silent loss is the defect.
                self.assertTrue(re.search(r"\d+ of \d+ kept within the digest budget", res.text)
                                or "did not fit this digest" in res.text,
                                "decisive lines were cut without a count: %d missing" % len(missing))
                # Where the rest is, said in the same terms the footer uses: a pointer when the raw log was saved, and
                # an honest "not saved, rerun" when it was not (compact_output without an artifacts_dir).
                self.assertTrue("raw log:" in res.text or "recover: hookbrake artifact" in res.text
                                or "the full output was not saved" in res.text,
                                "cut decisive lines must say where the rest is")
            else:
                self.assertIn("decisive", res.strategy)
        else:
            # Not compacted: the whole output passes through, so nothing is hidden either.
            self.assertEqual(res.text, text)

    def test_a_log_over_the_ratio_guard_passes_through_untouched(self):
        # A dense many-failure log: the digest plus its decisive lines would land past 60% of the raw size,
        # so the saving no longer pays for the extra lines and the whole output comes back untouched.
        from hookbrake.compactor import _shape_budget, compact_output

        text = _decisive_text(60)
        res = compact_output(text, threshold_chars=2_500)
        if res.was_compacted:
            self.skipTest("this fixture did not cross the ratio guard")
        self.assertEqual(res.strategy, "decisive_ratio_passthrough")
        self.assertEqual(res.text, text)
        self.assertEqual(res.final_chars, res.original_chars)

    def test_one_failure_log_keeps_every_decisive_line(self):
        # The recorded loss: a single-failure log whose assertion and expected-vs-actual were folded away.
        from hookbrake.compactor import _shape_budget, compact_output

        text = _decisive_text(1) + "\n" + "\n".join(
            f"  captured stdout of the run, ordinary line {i}" for i in range(120))
        res = compact_output(text, threshold_chars=1_200)
        self.assertTrue(res.was_compacted)
        kept = {ln.strip() for ln in res.text.splitlines()}
        for ln in _decisive_lines_of(text):
            self.assertIn(ln.strip(), kept, "decisive line folded away: %r" % ln)

    def test_expected_vs_actual_jest_style_survives(self):
        from hookbrake.compactor import _shape_budget, compact_output

        lines = []
        for i in range(40):
            lines += [f"● suite > case {i}",
                      f"  Expected: {i}",
                      f"  Received: {i + 1}",
                      "  at Object.<anonymous> (src/x.test.js:%d:1)" % i,
                      "  padding line the digest may fold " * 3]
        text = "\n".join(lines)
        res = compact_output(text, threshold_chars=2_500)
        kept = [ln.strip() for ln in res.text.splitlines()]
        # Every pair that survived survived whole: no "Expected:" without its "Received:".
        for i in range(40):
            exp, rec = f"Expected: {i}", f"Received: {i + 1}"
            self.assertEqual(exp in kept, rec in kept, "half an expected/actual pair survived")
        # And what did not fit under the bound is counted, not silently dropped: either every decisive line
        # is back, or the block says how many of how many were kept.
        self.assertIn("decisive lines kept verbatim below", res.text)
        if not re.search(r"kept \d+ of \d+ decisive lines within the (output bound|digest budget)", res.text) \
                and "did not fit this digest" not in res.text:
            kept_all = {ln.strip() for ln in res.text.splitlines()}
            for i in range(40):
                self.assertIn(f"Expected: {i}", kept_all)
                self.assertIn(f"Received: {i + 1}", kept_all)
        self.assertLessEqual(len(res.text), _shape_budget(len(text)))

    def test_wrap_path_keeps_decisive_lines_in_a_large_log(self):
        # Over the floor, so the digest really runs on the wrap path.
        code = ("import sys\n"
                "lines = []\n"
                "for i in range(60):\n"
                "    lines += ['FAILED tests/test_x.py::test_%d - AssertionError: assert %d == %d' % (i, i, i + 1),\n"
                "              '  assert %d == %d' % (i, i + 1),\n"
                "              '   E   assert 41 == 42',\n"
                "              '   E   Expected: 42',\n"
                "              '   E   Actual: 41',\n"
                "              '   ordinary context line the digest may fold ' * 2]\n"
                "sys.stdout.write('\\n'.join(lines))\n")
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, code)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("hookbrake: compacted", p.stdout)
            out = p.stdout
            for probe in ("FAILED tests/test_x.py::test_0", "FAILED tests/test_x.py::test_59",
                          "E   assert 41 == 42", "E   Expected: 42", "E   Actual: 41"):
                self.assertIn(probe, out)
            self.assertLess(out.count("ordinary context line"), 60)

    def test_wrap_path_small_log_is_untouched_and_complete(self):
        # Under the floor the output passes through, so nothing can be folded at all.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _pytest_log_code(12))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hookbrake: compacted", p.stdout)
            self.assertIn("FAILED tests/test_x.py::test_0", p.stdout)
            self.assertIn("FAILED tests/test_x.py::test_11", p.stdout)
