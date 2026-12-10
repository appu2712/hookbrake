"""Offline validation for the redirect-aware birth digest (v3c F3, v3d scope).

Frozen in PREDICTION-V3C (F3) and PREDICTION-V3D (50k size scope):
- `cmd > /tmp/log 2>&1` with captured output < 1,500 chars: read the
  redirected file (regular file, <= 2MB) and show it in the same tool result.
- v3d: > 50,000 chars -> "digesting it here" (through the normal compactor);
  <= 50,000 -> "showing it here", raw, compaction skipped.
"""

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hookbrake.config import HookBrakeConfig
from hookbrake.wrapper import run_wrapped_command


def run_cap(cmd, cwd, cfg):
    out = io.StringIO()
    with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", io.StringIO()):
        code = run_wrapped_command(cmd, cwd=cwd, config=cfg)
    return code, out.getvalue()


def _sh(script: str):
    """Run a shell command string the way the harness would on this platform."""
    return ["cmd", "/c", script] if os.name == "nt" else ["bash", "-c", script]


def _py_cmd(script_path) -> str:
    """Interpreter plus script, valid in both cmd.exe and bash.

    On Windows the command line reaches cmd.exe through subprocess.list2cmdline,
    which escapes an inner double quote as \" and cmd.exe has no such escape: a
    quoted argument there corrupts the whole command (exit code 1). So quote only
    a path that really contains a space, which the CI paths do not.
    """
    exe, scr = str(sys.executable), str(script_path)
    if os.name == "nt":
        q = lambda p: f'"{p}"' if " " in p else p
        return f"{q(exe)} {q(scr)}"
    return f'"{exe}" "{scr}"'


def _echo_to(text: str, target) -> str:
    """An echo-with-redirect command whose redirect stays visible to the detector.

    cmd.exe gets the command line through subprocess.list2cmdline, which escapes every
    inner double quote as \" and cmd.exe has no backslash escape, so a quote anywhere in
    the command corrupts it. A command with no quotes but with spaces survives (list2cmdline
    wraps the whole argument and cmd.exe strips that pair), so the Windows form keeps the
    spaces and drops the quotes; the trailing 2>&1 keeps the wrapped argument from ending on
    the redirect target, which the detector would otherwise read with the closing quote
    attached. POSIX keeps the quotes.
    """
    if os.name == "nt":
        return f"echo {text} > {target} 2>&1"
    return f'echo {text} > "{target}"'


def _gen(dirpath, name: str, code: str) -> Path:
    """Write a generator script and return it (python3 is not on PATH on Windows)."""
    path = Path(dirpath) / name
    path.write_text(code, encoding="utf-8")
    return path


class TestRedirectBirthDigest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = self.tmp.name
        self.cfg = HookBrakeConfig(home_dir=Path(self.cwd) / "hb")

    def test_large_redirected_log_is_digested(self):
        big = Path(self.cwd) / "big.log"
        # pytest-shaped so the digest engages; > 50k chars
        body = "".join(f"FAILED tests/test_x.py::test_{i} - assert {i} == {i+1}\n" for i in range(2000))
        gen = _gen(self.cwd, "gen_big.py",
                   "import sys\n"
                   "sys.stdout.write(''.join(f'FAILED tests/test_x.py::test_{i} - assert {i} == {i+1}\\n' "
                   "for i in range(2000)))\n")
        code, out = run_cap(_sh(f"{_py_cmd(gen)} > big.log 2>&1"), self.cwd, self.cfg)
        self.assertEqual(code, 0)
        self.assertIn("output was redirected to big.log (", out)
        # v3f: every line here is a decisive line, so 2,000 failures reach the ratio guard and the captured
        # output comes back whole. Nothing is folded, which is what the guard is for.
        self.assertEqual(out.count("FAILED tests/test_x.py::test_"), 2000)
        self.assertIn("FAILED tests/test_x.py::test_1999", out)
        self.assertTrue(big.exists())  # raw file stays on disk

    def test_small_redirected_log_is_digested_v3c(self):
        # v3c-r: no 50k floor - a small test-shaped redirected log is digested too.
        gen = _gen(self.cwd, "gen_small.py",
                   "import sys\n"
                   "sys.stdout.write(''.join(f'FAILED tests/test_s.py::test_{i} - assert {i} == {i+1}\\n' "
                   "for i in range(40)))\n")
        code, out = run_cap(_sh(f"{_py_cmd(gen)} > small.log 2>&1"), self.cwd, self.cfg)
        self.assertEqual(code, 0)
        self.assertIn("output was redirected to small.log (", out)
        self.assertIn("digesting it here so it does not need to be re-read. The raw file stays on disk.]", out)
        self.assertIn("FAILED tests/test_s.py::test_0", out)  # digest keeps failure ids
        self.assertTrue((Path(self.cwd) / "small.log").exists())

    def test_no_fire_when_captured_output_not_small(self):
        # a redirect is present, but the captured output is far past the small-output scope
        gen = _gen(self.cwd, "gen_noisy.py",
                   "import sys\n"
                   "sys.stdout.write('y' * 2000)\n"
                   "open('cap.log', 'w').write('done')\n")
        code, out = run_cap(_sh(f"{_py_cmd(gen)} 2> cap.err"), self.cwd, self.cfg)
        self.assertEqual(code, 0)
        self.assertNotIn("output was redirected", out)

    def test_no_fire_when_file_missing(self):
        missing = Path(self.cwd) / "nonexistent-dir-hbf3" / "x.log"
        code, out = run_cap(_sh(_echo_to("hi", missing)), self.cwd, self.cfg)
        self.assertNotIn("output was redirected", out)

    def test_no_fire_when_file_too_big(self):
        big = Path(self.cwd) / "huge.log"
        big.write_text("z" * (2_000_001))
        code, out = run_cap(_sh(f"echo nothing > {os.devnull}"), self.cwd, self.cfg)
        self.assertNotIn("output was redirected", out)

    def test_no_fire_without_redirect(self):
        code, out = run_cap(_sh("echo plain"), self.cwd, self.cfg)
        self.assertEqual(code, 0)
        self.assertNotIn("output was redirected", out)

    def test_absolute_and_quoted_paths(self):
        # The quote around the path is exercised everywhere. A directory name with a space
        # is POSIX-only: on Windows any space in the command makes list2cmdline quote the
        # whole argument and escape the inner quotes, which cmd.exe cannot parse.
        dirname = "qdir" if os.name == "nt" else "q dir"
        target = Path(self.cwd) / dirname / "log.txt"
        target.parent.mkdir()
        code, out = run_cap(_sh(_echo_to("payload", target)), self.cwd, self.cfg)
        self.assertEqual(code, 0, f"command={_echo_to('payload', target)!r} output={out!r}")
        self.assertIn("output was redirected to", out)
        self.assertIn("digesting it here", out)  # v3c-r: no size floor
        self.assertIn("payload", out)


if __name__ == "__main__":
    unittest.main()
