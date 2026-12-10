"""The retrieve banner must reach the model-visible output on the WRAP path.

Antigravity's PostToolUse cannot change a result, so its compaction happens inside
`hookbrake wrap`. The banner was first wired only into the PostToolUse compaction, which
meant three live agy runs never saw it. This test drives the real wrap CLI, the same path
the agy hook uses, and asserts the banner is the first line and carries the handle.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")
FIX = Path(__file__).resolve().parent / "fixtures"


def _wrap(env_extra, d):
    home = Path(d) / "hb-home"
    home.mkdir(exist_ok=True)
    fixture = FIX / "noisy_pytest_1fail59pass.txt"
    cmdfile = Path(d) / "cmd.sh"
    cmdfile.write_text(f"cat '{fixture}'\n", encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home),
               HOOKBRAKE_DIGEST_MIN_CHARS="0", **env_extra)
    p = subprocess.run(
        [sys.executable, "-c", "import sys; from hookbrake.cli import main; sys.exit(main())", "wrap", "--cmd-file", str(cmdfile)],
        capture_output=True, text=True, env=env, timeout=60,
    )
    return p, home


class TestWrapRetrieveBanner(unittest.TestCase):
    def test_banner_is_first_line_on_wrap_path(self):
        with tempfile.TemporaryDirectory() as d:
            p, home = _wrap({"HOOKBRAKE_RETRIEVE_BANNER": "1"}, d)
            self.assertEqual(p.returncode, 0, p.stderr[:500])
            first = p.stdout.splitlines()[0]
            self.assertTrue(first.startswith("[hookbrake: this output was trimmed from "), first[:120])
            m = re.search(r"hookbrake retrieve (hb-[0-9a-f]+)", first)
            self.assertIsNotNone(m, "handle missing from the banner")
            self.assertIn("Do not re-run the command", first)
            self.assertTrue(any(home.joinpath("artifacts").glob("*.log")))

    def test_no_banner_without_the_switch(self):
        with tempfile.TemporaryDirectory() as d:
            p, _ = _wrap({}, d)
            self.assertEqual(p.returncode, 0, p.stderr[:500])
            self.assertFalse(p.stdout.startswith("[hookbrake: this output was trimmed"))


if __name__ == "__main__":
    unittest.main()
