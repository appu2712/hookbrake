import unittest

from hookbrake.compactor import compact_output
from hookbrake.config import HookBrakeConfig


def _log(n):
    return "\n".join(f"line {i} of a noisy build log with some text here" for i in range(n))


class TestMinInputFloor(unittest.TestCase):
    """compact_min_input_chars is opt-in (default 0 = off)."""

    def test_default_is_off(self):
        self.assertEqual(HookBrakeConfig().compact_min_input_chars, 0)
        self.assertEqual(HookBrakeConfig().compact_threshold_chars, 2500)

    def test_library_default_compacts_as_before(self):
        text = _log(300)
        self.assertTrue(compact_output(text, threshold_chars=4000).was_compacted)

    def test_floor_passes_small_output_through(self):
        text = _log(150)
        self.assertTrue(4000 < len(text) <= 12000)
        r = compact_output(text, threshold_chars=4000, min_input_chars=12000)
        self.assertFalse(r.was_compacted)
        self.assertEqual(r.text, text)

    def test_floor_still_compacts_large_output(self):
        text = _log(1000)
        r = compact_output(text, threshold_chars=4000, min_input_chars=12000)
        self.assertTrue(r.was_compacted)
        self.assertLess(len(r.text), len(text))

    def test_explicit_threshold_4000_unchanged_by_default(self):
        text = _log(150)
        self.assertTrue(compact_output(text, threshold_chars=4000).was_compacted)


def _pytest_log(inner_lines=40, e_lines=3, failures=1, passed=300):
    out = ["." * 70 + " [100%]"] if passed else []
    out += ["=" * 20 + " FAILURES " + "=" * 20]
    for f in range(failures):
        out += [f"_____ test_f{f} _____", "", "    def test_x():", ">       assert outer == inner"]
        out += [f"E       AssertionError: boom {f}"] + [f"E         detail {k} of the comparison" for k in range(e_lines - 1)]
        out += [f"t.py:{10 + f}: AssertionError", "----- Captured stdout call -----"]
        out += ["nested report line number %d with extra words to add some width" % k for k in range(inner_lines)]
    out += ["=" * 20 + " short test summary info " + "=" * 20]
    out += [f"FAILED t.py::test_f{f} - AssertionError" for f in range(failures)]
    out += [f"=== {failures} failed, {passed} passed in 1.00s ==="]
    return "\n".join(out)


class TestFewFailuresKeptWhole(unittest.TestCase):
    def test_single_failure_with_captured_output_is_not_cut(self):
        text = _pytest_log(inner_lines=60)
        self.assertGreater(len(text), 4000)
        r = compact_output(text, threshold_chars=4000)
        self.assertNotIn("hookbrake omitted", r.text)
        for k in (0, 30, 59):
            self.assertIn("nested report line number %d " % k, r.text)

    def test_many_failures_still_use_digest(self):
        text = _pytest_log(inner_lines=60, failures=6)
        r = compact_output(text, threshold_chars=4000)
        self.assertTrue(r.was_compacted)
        self.assertIn("hookbrake omitted", r.text)

    def test_huge_single_failure_still_digested_within_budget(self):
        text = _pytest_log(inner_lines=2000)
        r = compact_output(text, threshold_chars=4000)
        self.assertTrue(r.was_compacted)
        self.assertLess(len(r.text), len(text) // 4)


class TestWiring(unittest.TestCase):
    """The setting reaches the wrap path."""

    def run_wrap(self, **cfg_kw):
        import contextlib, io, sys, tempfile
        from pathlib import Path
        from hookbrake.wrapper import run_wrapped_command
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as h:
            cfg = HookBrakeConfig(home_dir=Path(h), **cfg_kw)
            code = "print('\\n'.join('line %d of a noisy build log with some text here' % i for i in range(150)))"
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                run_wrapped_command([sys.executable, "-c", code], session_id="w", cwd=d, config=cfg)
            return out.getvalue()

    def test_off_by_default_compacts(self):
        # v2: an unknown command's plain noise under 2x the threshold passes through
        # (see test_passthrough_boundary); compaction-on-by-default is pinned here with
        # test-runner-shaped output, which the digest always compacts.
        import contextlib, io, sys, tempfile
        from pathlib import Path
        from hookbrake.wrapper import run_wrapped_command
        code = (
            "print('= test session starts ='); "
            "print('\\n'.join('noise build line %d with some ordinary text here' % i for i in range(150))); "
            "print('=== 150 passed in 1.23s ===')"
        )
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as h:
            # digest_min_chars=0: this pins compaction-on-by-default, not the v3f size floor.
            cfg = HookBrakeConfig(home_dir=Path(h), digest_min_chars=0)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                run_wrapped_command([sys.executable, "-c", code], session_id="w", cwd=d, config=cfg)
            self.assertIn("hookbrake: compacted", out.getvalue())

    def test_floor_reaches_wrap(self):
        out = self.run_wrap(compact_min_input_chars=12000)
        self.assertNotIn("hookbrake: compacted", out)
        self.assertIn("line 149 of a noisy", out)


if __name__ == "__main__":
    unittest.main()
