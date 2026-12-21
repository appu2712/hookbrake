"""Offline tests for `hookbrake wrap --cmd-file` (agent-CLI hook handoff adapter).

No model calls, no network: every case runs a local script through the wrapper and
compares with the same script run directly by the platform shell.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hookbrake.cli import _expand_cmd_file, main
from hookbrake.config import HookBrakeConfig

BASH = shutil.which("bash")

SCRIPT_HARD = """x=$(printf 'a b "q" $NOT_SET | pipe')
printf '%s\\n' "$x" > out.txt
cat out.txt | tr 'a-z' 'A-Z'
printf 'line2\\n'
"""


@unittest.skipIf(os.name == "nt" or not BASH, "posix bash required")
class TestExpandCmdFile(unittest.TestCase):
    def test_builds_shell_c_argv(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_bytes(SCRIPT_HARD.encode("utf-8"))
            argv = _expand_cmd_file(str(f))
        self.assertEqual(argv[0], "bash")  # literal name: $0 matches a direct `bash -c`
        self.assertEqual(argv[1], "-c")
        self.assertEqual(argv[2], SCRIPT_HARD)  # exact bytes, one argv element

    def test_missing_file_raises(self):
        with self.assertRaises(OSError):
            _expand_cmd_file("/no/such/cmd-file-xyz.sh")

    def test_invalid_utf8_file_rejected_loudly(self):
        """The command handed IN must be valid UTF-8 text; raw non-UTF-8 bytes in the cmd
        file fail loudly at expansion (surrogateescape would break downstream encoding)."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_bytes(b"printf 'a\xffb'\n")  # raw 0xff byte in the script itself
            with self.assertRaises(UnicodeDecodeError):
                _expand_cmd_file(str(f))


@unittest.skipIf(os.name == "nt" or not BASH, "posix bash required")
class TestWrapCmdFileEndToEnd(unittest.TestCase):
    """Full CLI path: hookbrake wrap --cmd-file f. Captures real stdout/stderr."""

    def _run_cli(self, argv, cwd, env=None):
        cfg_home = Path(cwd) / "hb-home"
        cfg = HookBrakeConfig(home_dir=cfg_home)
        with mock.patch("hookbrake.cli.load_config", return_value=cfg):
            return main(argv), None

    def _run_direct(self, script, cwd):
        return subprocess.run([BASH, "-c", script], cwd=cwd, capture_output=True, timeout=30)

    def test_pipes_redirects_quotes_dollar_newline_match_direct_shell(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_text(SCRIPT_HARD, encoding="utf-8")
            direct = self._run_direct(SCRIPT_HARD, d)
            # capture wrapper stdout
            import io

            buf, err = io.StringIO(), io.StringIO()
            cfg = HookBrakeConfig(home_dir=Path(d) / "hb-home")
            # run from the temp dir: the script's `> out.txt` redirect must not land in the
            # repository working tree (it used to, and left an untracked out.txt behind)
            cwd0 = os.getcwd()
            os.chdir(d)
            try:
                with mock.patch("hookbrake.cli.load_config", return_value=cfg), \
                     mock.patch("sys.stdout", buf), mock.patch("sys.stderr", err):
                    rc = main(["wrap", "--cmd-file", str(f)])
            finally:
                os.chdir(cwd0)
            self.assertEqual(rc, direct.returncode)
            # This branch inlines a redirected file and marks it, so the guarded arm carries the
            # child's bytes followed by the notice and the file body. Byte-identity holds up to that
            # documented addition, and the child's own bytes come through unchanged.
            direct_out = direct.stdout.decode("utf-8", "replace")
            got = buf.getvalue()
            self.assertTrue(got.startswith(direct_out), got)
            self.assertIn("output was redirected to", got)

    def test_exit_code_propagates(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_text("exit 3\n", encoding="utf-8")
            cfg = HookBrakeConfig(home_dir=Path(d) / "hb-home")
            with mock.patch("hookbrake.cli.load_config", return_value=cfg), \
                 mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                rc = main(["wrap", "--cmd-file", str(f)])
            self.assertEqual(rc, 3)

    def test_cwd_and_env_inherited(self):
        # real subprocess with cwd=d: the wrapped command must inherit the CLI's
        # working directory and environment (no mocks involved)
        src = Path(__file__).resolve().parents[1] / "src"
        with tempfile.TemporaryDirectory() as d:
            script = "printf '%s|%s' \"$PWD\" \"$HB_T_MARKER\"\n"
            f = Path(d) / "cmd.sh"
            f.write_text(script, encoding="utf-8")
            # Pinned to hold: this test asserts the documented hold-mode newline normalisation.
            env = dict(os.environ, PYTHONPATH=str(src), HOOKBRAKE_HOME=str(Path(d) / "hb-home"),
                       HOOKBRAKE_WRAP_MODE="hold",
                       HB_T_MARKER="mark-1")
            p = subprocess.run(
                [sys.executable, "-c",
                 "import sys; from hookbrake.cli import main; sys.exit(main())",
                 "wrap", "--cmd-file", str(f)],
                cwd=d, env=env, capture_output=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr.decode(errors="replace")[:300])
            self.assertIn(f"{d}|mark-1", p.stdout.decode(errors="replace"))

    def test_heredoc_multiline(self):
        script = "cat <<'EOF'\nhello $world\nEOF\n"
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_text(script, encoding="utf-8")
            direct = self._run_direct(script, d)
            import io

            buf = io.StringIO()
            cfg = HookBrakeConfig(home_dir=Path(d) / "hb-home")
            with mock.patch("hookbrake.cli.load_config", return_value=cfg), \
                 mock.patch("sys.stdout", buf), mock.patch("sys.stderr"):
                rc = main(["wrap", "--cmd-file", str(f)])
            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue(), direct.stdout.decode())

    def test_nested_in_subshell_with_trap(self):
        """gemini-cli's shell tool wraps the final command string in a subshell with a
        background-pid trap (shell.ts). The wrapped command must survive that nesting:
        same output bytes and exit code as the direct script."""
        with tempfile.TemporaryDirectory() as d:
            script = "printf 'inner ok\\n'; exit 7\n"
            f = Path(d) / "cmd.sh"
            f.write_text(script, encoding="utf-8")
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent.parent / "src"))
            outer = (
                "trap 'echo trap-fired >&2' EXIT; "
                f"( {sys.executable} -c \"import sys; from hookbrake.cli import main; sys.exit(main())\" wrap --cmd-file '{f}' )"
            )
            proc = subprocess.run([BASH, "-c", outer], cwd=d, env=env,
                                  capture_output=True, timeout=60)
            self.assertEqual(proc.returncode, 7, proc.stderr.decode())
            self.assertIn(b"inner ok", proc.stdout)

    def test_dollar_zero_is_bash(self):
        """Literal 'bash' argv[0] keeps $0 identical to a direct `bash -c` call."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_text("printf '%s' \"$0\"\n", encoding="utf-8")
            import io

            buf = io.StringIO()
            cfg = HookBrakeConfig(home_dir=Path(d) / "hb-home")
            with mock.patch("hookbrake.cli.load_config", return_value=cfg), \
                 mock.patch("sys.stdout", buf), mock.patch("sys.stderr"):
                rc = main(["wrap", "--cmd-file", str(f)])
            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().strip(), "bash")


@unittest.skipIf(os.name == "nt" or not BASH, "posix bash required")
class TestDocumentedNonPreservation(unittest.TestCase):
    """These tests assert the wrapper's ACTUAL current output treatment.
    They pin the disclosed contract: stdout/stderr are captured separately and emitted
    merged (stdout block first, then stderr), output is decoded UTF-8-with-replacement,
    background jobs block until their pipes close, and there is no streaming. When
    nothing is rewritten the bytes are the child's own, including its final newline or
    lack of one. Byte-exactness applies to the command handed IN and, on a pass-through,
    to the output handed back. If wrapper behavior changes, update these with it."""

    def _wrap(self, script, d):
        import io

        f = Path(d) / "cmd.sh"
        f.write_bytes(script if isinstance(script, bytes) else script.encode())
        buf, err = io.StringIO(), io.StringIO()
        cfg = HookBrakeConfig(home_dir=Path(d) / "hb-home")
        # Pinned to hold: the trailing-newline normalisation asserted below is the hold-mode contract, and an
        # inherited HOOKBRAKE_WRAP_MODE=stream in the developer's shell changed what was under test.
        with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold"}), \
             mock.patch("hookbrake.cli.load_config", return_value=cfg), \
             mock.patch("sys.stdout", buf), mock.patch("sys.stderr", err):
            rc = main(["wrap", "--cmd-file", str(f)])
        return rc, buf.getvalue(), err.getvalue()

    def test_streams_are_emitted_separately_in_arrival_order_within_each(self):
        """Fifth directive, section 3 replaced the merged contract: stdout goes to stdout, stderr to stderr.

        Order within a stream is preserved; order across streams is not, and cannot be, because they are separate
        channels. A host that needs one string merges through `execution.merge_streams` by name.
        """
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = self._wrap("echo out1; echo err1 >&2; echo out2; echo err2 >&2\n", d)
            self.assertEqual(rc, 0)
            self.assertLess(out.index("out1"), out.index("out2"))
            self.assertLess(err.index("err1"), err.index("err2"))
            self.assertNotIn("err1", out)
            self.assertNotIn("out1", err)

    def test_no_artificial_trailing_newline(self):
        """The wrapper emits the payload exactly as evaluated, so it does not add a newline the command did not
        print. This test used to assert the opposite ("abc\n"), which was the wrapper's own formatting leaking into
        the model-visible output and into the accounting."""
    def test_trailing_newline_is_not_added(self):
        # A guard that does nothing must cost nothing: the pass-through emits the child's own bytes,
        # including the absence of a final newline.
        with tempfile.TemporaryDirectory() as d:
            rc, out, _ = self._wrap("printf abc\n", d)
            self.assertEqual(rc, 0)
            self.assertEqual(out, "abc")

    def test_invalid_utf8_output_replaced(self):
        """A valid-UTF-8 script that EMITS invalid bytes: output is decoded with
        U+FFFD replacement (output side, not input side)."""
        with tempfile.TemporaryDirectory() as d:
            rc, out, _ = self._wrap(b"printf 'a\\xffb'\n", d)  # bash printf interprets \xff
            self.assertEqual(rc, 0)
            self.assertIn("a\ufffdb", out)

    def test_background_job_blocks_until_pipes_close(self):
        import time

        with tempfile.TemporaryDirectory() as d:
            t0 = time.monotonic()
            rc, out, _ = self._wrap("sleep 1 & echo started\n", d)
            blocked = time.monotonic() - t0
            self.assertEqual(rc, 0)
            self.assertIn("started", out)
            self.assertGreaterEqual(blocked, 0.9)  # waited for the backgrounded job's pipes

        with tempfile.TemporaryDirectory() as d:
            t0 = time.monotonic()
            rc, out, _ = self._wrap("sleep 1 >/dev/null 2>&1 & echo started\n", d)
            fast = time.monotonic() - t0
            self.assertEqual(rc, 0)
            self.assertLess(fast, 0.9)  # redirected background output returns promptly

    def test_missing_file_fails_loudly(self):
        import io

        err = io.StringIO()
        with mock.patch("sys.stderr", err), mock.patch("sys.stdout"):
            rc = main(["wrap", "--cmd-file", "/no/such/file-xyz.sh"])
        self.assertNotEqual(rc, 0)
        self.assertTrue(err.getvalue())

    def test_directory_as_cmd_file_fails_cleanly(self):
        import io

        err = io.StringIO()
        with mock.patch("sys.stderr", err), mock.patch("sys.stdout"):
            rc = main(["wrap", "--cmd-file", tempfile.gettempdir()])
        self.assertEqual(rc, 1)
        self.assertEqual(err.getvalue().strip(), "Error: wrap: cannot read --cmd-file", repr(err.getvalue()))
        self.assertNotIn("Traceback", err.getvalue())

    @unittest.skipUnless(os.name == "posix" and os.geteuid() != 0, "POSIX non-root")
    def test_unreadable_cmd_file_fails_cleanly(self):
        import io

        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_text("true\n", encoding="utf-8")
            f.chmod(0)
            err = io.StringIO()
            with mock.patch("sys.stderr", err), mock.patch("sys.stdout"):
                rc = main(["wrap", "--cmd-file", str(f)])
            self.assertEqual(rc, 1)
            self.assertEqual(err.getvalue().strip(), "Error: wrap: cannot read --cmd-file", repr(err.getvalue()))
            self.assertNotIn("Traceback", err.getvalue())

    def test_cmd_file_with_trailing_command_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cmd.sh"
            f.write_text("true\n", encoding="utf-8")
            import io

            err = io.StringIO()
            with mock.patch("sys.stderr", err), mock.patch("sys.stdout"):
                rc = main(["wrap", "--cmd-file", str(f), "--", "echo", "hi"])
            self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
