import os, sys, tempfile, unittest, subprocess, textwrap
from pathlib import Path
from unittest import mock

from hookbrake import rerun_delta
from hookbrake.config import load_config
from hookbrake import wrapper

NOISE = "\n".join(f"tests/test_x.py::test_{i} PASSED" for i in range(400))

def pytest_out(fails, passed=398):
    body = NOISE + "\n=== short test summary info ===\n" + "\n".join(f"FAILED {i} - {m}" for i, m in fails) + f"\n=== {len(fails)} failed, {passed} passed in 1.23s ===\n"
    return body

class Sigs(unittest.TestCase):
    def test_non_pytest_is_none(self):
        self.assertIsNone(rerun_delta.failure_signatures("hello"))
    def test_parse(self):
        s = rerun_delta.failure_signatures(pytest_out([("a.py::t1", "boom"), ("a.py::t2", "")]))
        self.assertEqual(set(s) - {rerun_delta._COUNTS_KEY}, {"a.py::t1", "a.py::t2"})
    def test_describe(self):
        a = {"x": "1", "y": "2"}
        self.assertIsNone(rerun_delta.describe(a, dict(a)))
        self.assertIn("now passing 1: y", rerun_delta.describe(a, {"x": "1"}))
        self.assertIn("new failures 1: z", rerun_delta.describe(a, {"x": "1", "y": "2", "z": "3"}))
        self.assertIn("changed message 1: x", rerun_delta.describe(a, {"x": "9", "y": "2"}))

class WrapRerun(unittest.TestCase):
    """Drives the wrapper the way a harness would: a child that prints the log and exits
    non-zero when it holds a pytest summary. The child is a python script, so this runs the
    same on Windows and POSIX without bash, cat or grep."""

    SHOW = (
        "import sys\n"
        "data = open(sys.argv[1], encoding='utf-8', errors='replace').read()\n"
        "sys.stdout.write(data)\n"
        "sys.exit(1 if 'short test summary' in data else 0)\n"
    )

    def _show_cmd(self, d, outfile):
        helper = Path(d) / "_show_log.py"
        helper.write_text(self.SHOW, encoding="utf-8")
        return [sys.executable, str(helper), str(outfile)]

    def run_wrap(self, d, outfile, capsys_buf):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            wrapper.run_wrapped_command(self._show_cmd(d, outfile), session_id="s", cwd=str(d), config=self.cfg)
        return buf.getvalue()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        p = mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(self.d / "hb"), "HOOKBRAKE_DB": str(self.d / "hb" / "s.db")})
        p.start(); self.addCleanup(p.stop)
        self.cfg = load_config(str(self.d))
        self.cfg.compact_threshold_chars = 500
        self.cfg.compact_min_input_chars = 500

    def test_same_then_delta(self):
        f = self.d / "o.txt"
        f.write_text(pytest_out([("a.py::t1", "boom"), ("a.py::t2", "bad")]))
        first = self.run_wrap(self.d, f, None)
        self.assertNotIn("Same 2 failing", first)
        second = self.run_wrap(self.d, f, None)
        art = self.d / "hb" / "artifacts"
        # The note ends with the pointer, so it is only emitted when the raw log was saved. When it is missing, name the
        # run that lost the file and what is on disk; "could not be saved" alone is not diagnosable.
        self.assertIn("Same 2 failing test(s)", second, (
            f"first run tail={first[-200:]!r}; second run tail={second[-200:]!r}; "
            f"artifacts={sorted(p.name for p in art.glob('*')) if art.is_dir() else 'no artifacts dir'}"
        ))
        self.assertIn("a.py::t1", second)
        self.assertIn("hookbrake", second)
        self.assertLess(len(second), len(first))
        f.write_text(pytest_out([("a.py::t1", "boom")]))
        third = self.run_wrap(self.d, f, None)
        self.assertIn("now passing 1: a.py::t2", third)
        self.assertNotIn("Same", third)
        f.write_text(pytest_out([("a.py::t1", "different")]))
        fourth = self.run_wrap(self.d, f, None)
        self.assertIn("changed message 1: a.py::t1", fourth)


    def test_param_ids_with_spaces(self):
        s = rerun_delta.failure_signatures(pytest_out([("a.py::t[a b - c]", "m")]))
        self.assertIn("a.py::t[a b", [k for k in s if k != rerun_delta._COUNTS_KEY][0])

    def test_error_lines(self):
        t = NOISE + "\n=== short test summary info ===\nERROR a.py::t1 - boom\n=== 1 error in 0.1s ===\n"
        s = rerun_delta.failure_signatures(t)
        self.assertIn("a.py::t1", s)

    def test_counts_change_is_not_same(self):
        a = rerun_delta.failure_signatures(pytest_out([("a::t", "m")], passed=398))
        b = rerun_delta.failure_signatures(pytest_out([("a::t", "m")], passed=100))
        self.assertIn("counts differ", rerun_delta.describe(a, b))
        self.assertIsNone(rerun_delta.describe(a, dict(a)))

    def test_reset_after_pass(self):
        f = self.d / "o.txt"
        f.write_text(pytest_out([("a.py::t1", "boom")]))
        self.run_wrap(self.d, f, None)
        f.write_text("all good\n")
        wrapper_out = self.run_wrap_code(self.d, f, 0)
        f.write_text(pytest_out([("a.py::t1", "boom")]))
        again = self.run_wrap(self.d, f, None)
        self.assertNotIn("Same", again)

    def run_wrap_code(self, d, outfile, code):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            wrapper.run_wrapped_command(self._show_cmd(d, outfile), session_id="s", cwd=str(d), config=self.cfg)
        return buf.getvalue()

    def test_session_and_cwd_isolation(self):
        f = self.d / "o.txt"
        f.write_text(pytest_out([("a.py::t1", "boom")]))
        self.run_wrap(self.d, f, None)
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            wrapper.run_wrapped_command(self._show_cmd(self.d, f), session_id="other", cwd=str(self.d), config=self.cfg)
        self.assertNotIn("Same", buf.getvalue())
        sub = self.d / "sub"; sub.mkdir()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            wrapper.run_wrapped_command(self._show_cmd(sub, f), session_id="s", cwd=str(sub), config=self.cfg)
        self.assertNotIn("Same", buf.getvalue())

if __name__ == "__main__":
    unittest.main()


def test_repeats_counter_and_stop_hint(tmp_path):
    from hookbrake.rerun_delta import bump_repeats, reset_repeats, same_failures_note
    cur = {"tests/t.py::t1": "abc123", "\0counts": "def456"}
    assert bump_repeats(tmp_path, "s", "/w", "pytest") == 1
    assert "No progress" not in same_failures_note(cur, "PTR", repeats=1)
    assert bump_repeats(tmp_path, "s", "/w", "pytest") == 2
    note = same_failures_note(cur, "PTR", repeats=2)
    assert "No progress in 2 consecutive identical full-suite runs" in note
    assert "honest end state is to stop" in note
    reset_repeats(tmp_path, "s", "/w", "pytest")
    assert bump_repeats(tmp_path, "s", "/w", "pytest") == 1

def test_repeats_reset_on_pass(tmp_path):
    from hookbrake.rerun_delta import bump_repeats, save_current, _reps_path
    bump_repeats(tmp_path, "s2", "/w", "pytest")
    assert _reps_path(tmp_path, "s2", "/w", "pytest").exists()
    save_current(tmp_path, "s2", "/w", "pytest", None)
    assert not _reps_path(tmp_path, "s2", "/w", "pytest").exists()

def test_repeats_isolated_by_session(tmp_path):
    from hookbrake.rerun_delta import bump_repeats
    assert bump_repeats(tmp_path, "a", "/w", "pytest") == 1
    assert bump_repeats(tmp_path, "b", "/w", "pytest") == 1
    assert bump_repeats(tmp_path, "a", "/w", "pytest") == 2
