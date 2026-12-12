"""The hookbrake arm adds one shell layer, so a command must reach bash unchanged in both arms.

This is the regression test for the bug where the hookbrake arm built its command with
json.dumps: a newline became the two characters backslash-n, survived the extra shell layer as a
literal backslash-n, and every multi-line command was corrupted ("pwd\\n" ran as "pwdn",
"cat log 2>/dev/null\\n" tried to open "/dev/nulln"). It needs no API key and no model.

Run: python benchmarks/test_command_passthrough.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agent_bench  # noqa: E402

# A newline, single and double quotes, a backslash, a dollar sign, a redirect and a multi-line body.
TRICKY = (
    'printf "first line\\n"\n'
    'echo "single \'q\' and double \\"q\\""\n'
    'echo "back\\\\slash"\n'
    'echo "dollar: $HOME"\n'
    'cat <<\'EOF\'\n'
    'heredoc line one\n'
    'heredoc line two\n'
    'EOF\n'
)

SIMPLE = "echo hello\n"


def run(command: str, arm: str, cwd: Path) -> tuple[int, str]:
    built = agent_bench.hookbrake_command(command) if arm == "hookbrake" else command
    return agent_bench.run_command(built, cwd)


@unittest.skipUnless(shutil.which("hookbrake"), "hookbrake is not on PATH; install it with `pip install -e .`")
class CommandPassthroughTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cwd = Path(tempfile.mkdtemp(prefix="hb-cmdtest-"))

    def test_multi_line_command_is_identical_in_both_arms(self) -> None:
        bare = run(TRICKY, "bare", self.cwd)
        hook = run(TRICKY, "hookbrake", self.cwd)
        self.assertEqual(bare[0], hook[0], "exit codes differ between arms")
        self.assertEqual(bare[1], hook[1], "tool output differs between arms")

    def test_single_line_command_is_identical_in_both_arms(self) -> None:
        bare = run(SIMPLE, "bare", self.cwd)
        hook = run(SIMPLE, "hookbrake", self.cwd)
        self.assertEqual(bare, hook)

    def test_trailing_newline_does_not_corrupt_the_command(self) -> None:
        # The exact shape that broke dep7: a real command with a trailing newline.
        command = "pwd\n"
        bare = run(command, "bare", self.cwd)
        hook = run(command, "hookbrake", self.cwd)
        self.assertEqual(bare[0], 0, "bare arm failed on a trivial command")
        self.assertEqual(bare[1].strip(), str(self.cwd))
        self.assertEqual(bare, hook)

    def test_failing_command_keeps_its_exit_code(self) -> None:
        command = "false\n"
        self.assertEqual(run(command, "bare", self.cwd)[0], 1)
        self.assertEqual(run(command, "hookbrake", self.cwd)[0], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
