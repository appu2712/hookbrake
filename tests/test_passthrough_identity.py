"""A guard with nothing to cut must cost nothing.

When no command's output crosses the digest floor, the wrapped run has to be indistinguishable from
the bare one in what the model sees: the same bytes, and no line the bare command did not print.
These cases are the small, ordinary commands that make up most of an agent's work.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

CASES = (
    "echo hi",
    "printf abc",                       # no trailing newline: the wrapper must not add one
    "echo one; echo two",
    "ls",
    "pwd",
    "cat missing.txt",                  # a failing command: same output, same exit code
    # `echo payload > out.txt` is deliberately absent: this branch inlines a redirected file and marks
    # it (test_execution_contract pins that as a documented deviation), so it is not a pass-through.
    "sh -c 'echo a; echo b >&2'",
    "grep -rn 'nothing-here' .",
    "false",
)

BASH = shutil.which("bash")


@unittest.skipUnless(BASH and os.name == "posix", "posix bash required")
class TestPassThroughIsFree(unittest.TestCase):
    def _run(self, command, cwd, env):
        # The bare command with its streams merged, and the wrapped one, whose stdout and stderr are
        # compared together: the wrapper keeps the two streams apart and the harness that captures a
        # tool call merges them, so what the model sees is the pair, in order.
        bare = subprocess.run([BASH, "-c", command], cwd=cwd, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
        wrapped = subprocess.run(
            [sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())",
             "wrap", "--session", "passthrough", "--", BASH, "-c", command],
            cwd=cwd, capture_output=True, text=True, env=env)
        return bare, wrapped

    def test_output_is_byte_identical(self):
        for command in CASES:
            with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as h:
                env = dict(os.environ, HOOKBRAKE_HOME=h)
                bare, wrapped = self._run(command, d, env)
                self.assertEqual(wrapped.stdout + wrapped.stderr, bare.stdout,
                                 f"{command!r} output changed")
                self.assertEqual(wrapped.returncode, bare.returncode, f"{command!r} exit code changed")
                self.assertNotIn("[hookbrake:", wrapped.stdout + wrapped.stderr,
                                 f"{command!r} injected a hookbrake line")


if __name__ == "__main__":
    unittest.main()
