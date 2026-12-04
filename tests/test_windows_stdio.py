"""Offline regressions for Windows-style consoles (cp1252 stdout), BOM'd command files and
user directories with spaces. No model calls, no network."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")
BASH = shutil.which("bash")


def _run(args, home, stdin=None, io_enc="cp1252"):
    env = dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING=io_enc, HOOKBRAKE_HOME=home)
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", *args], input=stdin, capture_output=True, env=env, timeout=60)


@unittest.skipIf(not BASH, "bash required for --cmd-file")
class TestCp1252Console(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # a home with a space in the user name, like C:\Users\Aprameya Acharya
        self.home = os.path.join(self.tmp.name, "Aprameya Acharya", ".hookbrake")
        os.makedirs(self.home)
        self.addCleanup(self.tmp.cleanup)

    def _cmd(self, body: bytes) -> str:
        f = Path(self.tmp.name) / "cmd.sh"
        f.write_bytes(body)
        return str(f)

    def test_wrap_unencodable_output_keeps_output_and_exit_code(self):
        # U+2713 and a CJK char do not exist in cp1252; \xff is invalid UTF-8 (becomes U+FFFD).
        f = self._cmd(b"printf 'ok \xe2\x9c\x93 \xe4\xb8\xad caf\xc3\xa9\\n'; printf '\\377\\n'; exit 3")
        p = _run(["wrap", "--session", "w1", "--cmd-file", f], self.home)
        self.assertEqual(p.returncode, 3, p.stderr)  # the command's own exit code, not 1
        self.assertNotIn(b"charmap", p.stderr)
        out = p.stdout.decode("cp1252")
        self.assertIn("ok ? ? caf\u00e9", out)  # encodable text unchanged

    def test_wrap_plain_ascii_unchanged(self):
        p = _run(["wrap", "--session", "w2", "--cmd-file", self._cmd(b"echo hello")], self.home)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, b"hello"))

    def test_error_message_path_does_not_crash(self):
        p = _run(["wrap", "--session", "w3", "--cmd-file", os.path.join(self.tmp.name, "n\u00fcll.sh")], self.home)
        self.assertEqual(p.returncode, 1)
        self.assertNotIn(b"charmap", p.stderr)

    def test_compact_and_redact_with_unicode(self):
        text = ("line \u2713 \u4e2d caf\u00e9 AKIAIOSFODNN7EXAMPLE\n" * 400).encode("utf-8")
        p = _run(["compact", "-"], self.home, stdin=text)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = _run(["redact", "-"], self.home, stdin=text)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn(b"AKIAIOSFODNN7EXAMPLE", p.stdout)

    def test_bom_in_command_file_is_ignored(self):
        p = _run(["wrap", "--session", "w4", "--cmd-file", self._cmd(b"\xef\xbb\xbfecho bom")], self.home)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, b"bom"))

    def test_crlf_command_file_runs(self):
        p = _run(["wrap", "--session", "w5", "--cmd-file", self._cmd(b"echo one\r\necho two\r\n")], self.home)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.decode().split(), ["one", "two"])


if __name__ == "__main__":
    unittest.main()
