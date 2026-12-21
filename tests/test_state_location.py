"""Where HookBrake keeps its state, and what the project sees of it.

An agent's HOME is sometimes the project it works in. State under the home directory then lands in
the checkout: it shows in `git status` and `ls`, and the agent the guard is guarding can read it.
State now lives outside every checkout, one directory per home, and the Codex hook file - which has
to stay in the project - is kept out of `git status` by a local exclude.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")


@unittest.skipUnless(os.name == "posix", "the outside-the-checkout location is POSIX")
class TestStateLocation(unittest.TestCase):
    def _home(self, legacy=False):
        home = tempfile.mkdtemp(prefix="hbhome-")
        if legacy:
            # A real install, not just a directory: an empty ~/.hookbrake is not evidence of one and must not
            # capture the state directory (see tests/test_state_home_identity.py).
            Path(home, ".hookbrake").mkdir()
            Path(home, ".hookbrake", "state.db").write_text("", encoding="utf-8")
        return home

    def test_state_is_not_inside_the_home_directory(self):
        home = self._home()
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from hookbrake.config import _default_home\n"
                "print(_default_home())" % SRC)
        env = {**os.environ, "HOME": home, "USERPROFILE": home}
        env.pop("HOOKBRAKE_HOME", None)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        state = out.stdout.strip()
        self.assertFalse(state.startswith(home), f"state landed in the home directory: {state}")
        self.assertTrue(state.startswith("/var/tmp/") or "state" in state, state)

    def test_an_existing_install_keeps_its_directory(self):
        home = self._home(legacy=True)
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from hookbrake.config import _default_home\n"
                "print(_default_home())" % SRC)
        env = {**os.environ, "HOME": home, "USERPROFILE": home}
        env.pop("HOOKBRAKE_HOME", None)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), str(Path(home, ".hookbrake")))

    def test_the_env_override_wins(self):
        home = self._home()
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from hookbrake.config import _default_home\n"
                "print(_default_home())" % SRC)
        env = {**os.environ, "HOME": home, "HOOKBRAKE_HOME": str(Path(home, "chosen"))}
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), str(Path(home, "chosen")))

    def test_codex_install_leaves_git_status_clean(self):
        from hookbrake.installer import install_hooks

        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            (repo / "src").mkdir()
            (repo / "src" / "app.py").write_text("print(1)\n")
            subprocess.run(["git", "init", "-q", "."], cwd=repo, check=True)
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
                           cwd=repo, check=True)
            before = subprocess.run(["git", "status", "--short"], cwd=repo, capture_output=True, text=True).stdout
            install_hooks(codex=True, project_dir=repo)
            after = subprocess.run(["git", "status", "--short"], cwd=repo, capture_output=True, text=True).stdout
            self.assertEqual(before, after, "the install added a line to git status")
            self.assertEqual(after.strip(), "")
            self.assertTrue((repo / ".codex" / "hooks.json").is_file())


if __name__ == "__main__":
    unittest.main()
