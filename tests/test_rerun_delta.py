import os, sys, tempfile, unittest, subprocess, textwrap
from pathlib import Path
from unittest import mock

from hookbrake import rerun_delta
from hookbrake.config import load_config
from hookbrake import wrapper

NOISE = "\n".join(f"tests/test_x.py::test_{i} PASSED" for i in range(400))

def pytest_out(fails):
    body = NOISE + "\n=== short test summary info ===\n" + "\n".join(f"FAILED {i} - {m}" for i, m in fails) + f"\n=== {len(fails)} failed ===\n"
    return body

class Sigs(unittest.TestCase):
    def test_non_pytest_is_none(self):
        self.assertIsNone(rerun_delta.failure_signatures("hello"))
    def test_parse(self):
        s = rerun_delta.failure_signatures(pytest_out([("a.py::t1", "boom"), ("a.py::t2", "")]))
        self.assertEqual(set(s), {"a.py::t1", "a.py::t2"})
    def test_describe(self):
        a = {"x": "1", "y": "2"}
        self.assertIsNone(rerun_delta.describe(a, dict(a)))
        self.assertIn("now passing 1: y", rerun_delta.describe(a, {"x": "1"}))
        self.assertIn("new failures 1: z", rerun_delta.describe(a, {"x": "1", "y": "2", "z": "3"}))
        self.assertIn("changed message 1: x", rerun_delta.describe(a, {"x": "9", "y": "2"}))

class WrapRerun(unittest.TestCase):
    def run_wrap(self, d, outfile, capsys_buf):
        script = f"cat {outfile}; exit 1"
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            wrapper.run_wrapped_command(["bash", "-c", script], session_id="s", cwd=str(d), config=self.cfg)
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
        self.assertIn("Same 2 failing test(s)", second)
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

if __name__ == "__main__":
    unittest.main()
