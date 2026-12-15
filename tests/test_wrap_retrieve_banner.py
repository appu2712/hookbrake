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
    def test_the_route_appears_once_on_whichever_view_is_emitted(self):
        """The banner exists for the digest; the render carries the route in its own last line.

        Supervisor decision: the banner goes where the digest is the view, and where the render is the view its last
        line is the route, so a second banner would be duplicated information costing characters. What must hold either
        way is that the emitted view names the recovery route exactly once, and the handle is in it.
        """
        with tempfile.TemporaryDirectory() as d:
            p, home = _wrap({"HOOKBRAKE_RETRIEVE_BANNER": "1"}, d)
            self.assertEqual(p.returncode, 0, p.stderr[:500])
            out = p.stdout
            lines = out.splitlines()
            first, last = lines[0], lines[-1]
            banner = "[hookbrake: this output was trimmed from "
            if first.startswith(banner):
                # Digest view: the banner is first, carries the handle, and is the only route statement.
                self.assertIn("Do not re-run the command", first)
                m = re.search(r"hookbrake retrieve (hb-[0-9a-f]+)", first)
                self.assertIsNotNone(m, "handle missing from the banner")
                self.assertEqual(out.count("hookbrake: this output was trimmed from "), 1,
                                 "the banner is duplicated in the digest view")
            else:
                # Render view: the route is its last line, and no banner was bolted on as well.
                self.assertTrue(last.startswith("[hookbrake: "), last[:160])
                self.assertNotIn("this output was trimmed from", out,
                                 "a banner was added on top of a view that already carries the route")
                m = re.search(r"hookbrake retrieve (hb-[0-9a-f]+)", last)
                self.assertIsNotNone(m, "handle missing from the render's route line")
            self.assertEqual(len(re.findall(r"hookbrake retrieve hb-[0-9a-f]+", out)), 1,
                             "the route must be stated once, not once per view")
            self.assertTrue(any(home.joinpath("artifacts").glob("*.log")))

    def test_no_banner_without_the_switch(self):
        with tempfile.TemporaryDirectory() as d:
            p, _ = _wrap({}, d)
            self.assertEqual(p.returncode, 0, p.stderr[:500])
            self.assertFalse(p.stdout.startswith("[hookbrake: this output was trimmed"))


if __name__ == "__main__":
    unittest.main()
