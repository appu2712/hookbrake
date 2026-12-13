"""Where HookBrake keeps its state, and what happens to an existing ~/.hookbrake on upgrade.

The old default was ~/.hookbrake: named after the product, at the top of the agent's own home, and
therefore the first thing an exploring agent reads. The default is now a state directory outside the
project, the legacy directory is migrated once instead of being silently abandoned, and the state
directory stays owner-only.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")


def state_dir(home) -> Path:
    """The default state directory for a given home (no XDG_STATE_HOME, no HOOKBRAKE_HOME)."""
    return Path(home, ".local", "state", "hookbrake")


def run_cli(home, extra_env=None, argv=("paths", "--json")):
    env = {k: v for k, v in os.environ.items() if k not in ("HOOKBRAKE_HOME", "XDG_STATE_HOME")}
    env.update({"HOME": str(home), "USERPROFILE": str(home), "PYTHONPATH": SRC})
    env.update(extra_env or {})
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", *argv],
                          capture_output=True, text=True, env=env, timeout=120)


class TestDefaultLocation(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.home = Path(self.t.name, "home")
        self.home.mkdir()
        self.addCleanup(self.t.cleanup)

    def reported(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)["state_directory"]

    def test_default_is_local_state_inside_home(self):
        got = self.reported(run_cli(self.home))
        self.assertEqual(Path(got), state_dir(self.home))
        self.assertTrue(Path(got).is_dir())
        # Not the old product-named directory at the top of the home.
        self.assertFalse(Path(self.home, ".hookbrake").exists())

    def test_xdg_state_home_is_honoured(self):
        xdg = Path(self.t.name, "xdg")
        got = self.reported(run_cli(self.home, {"XDG_STATE_HOME": str(xdg)}))
        self.assertEqual(Path(got), xdg / "hookbrake")

    def test_env_override_wins_and_migrates_nothing(self):
        explicit = Path(self.t.name, "explicit")
        legacy = Path(self.home, ".hookbrake")
        legacy.mkdir()
        (legacy / "config.toml").write_text("strict_policy = true\n", encoding="utf-8")
        got = self.reported(run_cli(self.home, {"HOOKBRAKE_HOME": str(explicit)}))
        self.assertEqual(Path(got), explicit)
        self.assertTrue((legacy / "config.toml").exists(), "an explicit home must not touch the legacy dir")
        self.assertFalse(state_dir(self.home).exists())

    def test_state_dir_is_owner_only(self):
        loose = state_dir(self.home)
        loose.mkdir(parents=True)
        os.chmod(loose, 0o755)
        self.reported(run_cli(self.home))
        mode = stat.S_IMODE(loose.stat().st_mode)
        self.assertEqual(mode, 0o700, oct(mode))

    @unittest.skipUnless(os.name == "posix", "needs POSIX permissions")
    def test_falls_back_outside_the_home_when_home_is_not_writable(self):
        os.chmod(self.home, 0o500)
        self.addCleanup(os.chmod, self.home, 0o700)
        proc = run_cli(self.home)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = Path(json.loads(proc.stdout)["state_directory"])
        uid = os.getuid()
        self.assertEqual(got, Path("/var/tmp") / f"hookbrake-{uid}")
        self.assertEqual(stat.S_IMODE(got.stat().st_mode), 0o700, "fallback dir must be owner-only")
        # Leave the machine as we found it: only remove the directory this test created.
        self.addCleanup(lambda: got.exists() and not any(got.iterdir()) and got.rmdir())


class TestLegacyMigration(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.home = Path(self.t.name, "home")
        self.home.mkdir()
        self.legacy = Path(self.home, ".hookbrake")
        self.legacy.mkdir()
        (self.legacy / "config.toml").write_text("strict_policy = true\n", encoding="utf-8")
        (self.legacy / "artifacts").mkdir()
        (self.legacy / "artifacts" / "abc123.log").write_text("raw output\n", encoding="utf-8")
        (self.legacy / "state.db").write_bytes(b"sqlite-ish")
        self.addCleanup(self.t.cleanup)

    def test_legacy_state_is_moved_not_orphaned(self):
        proc = run_cli(self.home)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        new = state_dir(self.home)
        self.assertEqual(Path(json.loads(proc.stdout)["state_directory"]), new)
        self.assertEqual((new / "config.toml").read_text(encoding="utf-8"), "strict_policy = true\n")
        self.assertEqual((new / "state.db").read_bytes(), b"sqlite-ish")
        self.assertEqual((new / "artifacts" / "abc123.log").read_text(encoding="utf-8"), "raw output\n")
        self.assertFalse(self.legacy.exists(), "the legacy directory should be gone after the move")
        self.assertIn("moved state", proc.stderr)

    def test_migration_happens_once_and_stays_quiet(self):
        self.assertEqual(run_cli(self.home).returncode, 0)
        again = run_cli(self.home)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertNotIn("moved state", again.stderr)

    def test_existing_new_dir_wins_and_legacy_is_left_alone(self):
        new = state_dir(self.home)
        new.mkdir(parents=True)
        (new / "config.toml").write_text("strict_policy = false\n", encoding="utf-8")
        proc = run_cli(self.home)
        self.assertEqual(Path(json.loads(proc.stdout)["state_directory"]), new)
        self.assertEqual((new / "config.toml").read_text(encoding="utf-8"), "strict_policy = false\n")
        self.assertTrue((self.legacy / "config.toml").exists())

    def test_oversized_legacy_state_is_kept_and_reported(self):
        # In-process so the size cap can be lowered: the directory is used where it is rather than
        # moved during a hook call, and the message says how to move it.
        code = (
            "import json, sys\n"
            "from pathlib import Path\n"
            "import hookbrake.config as c\n"
            "c._MIGRATE_MAX_BYTES = 1\n"
            "print(json.dumps(str(c._default_home())))\n"
        )
        env = {k: v for k, v in os.environ.items() if k not in ("HOOKBRAKE_HOME", "XDG_STATE_HOME")}
        env.update({"HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONPATH": SRC})
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(Path(json.loads(proc.stdout)), self.legacy)
        self.assertTrue((self.legacy / "config.toml").exists())
        self.assertIn("too large to move", proc.stderr)


class TestSelfProtectionCoversStateDir(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, SRC)
        self.addCleanup(lambda: sys.path.remove(SRC) if SRC in sys.path else None)

    def _config(self, home):
        from hookbrake.config import HookBrakeConfig
        return HookBrakeConfig(home_dir=Path(home))

    def test_write_to_state_dir_is_protected(self):
        from hookbrake.firewall import _self_protected_path
        home = Path("/home/agent/.local/state/hookbrake")
        cfg = self._config(home)
        for target in (
            "/home/agent/.local/state/hookbrake/config.toml",
            "/home/agent/.hookbrake/config.toml",
            "/var/tmp/hookbrake-1000/config.toml",
            "/work/repo/hookbrake.toml",
            "/home/agent/.claude/settings.json",
        ):
            self.assertTrue(_self_protected_path(target, cfg), target)

    def test_custom_state_dir_is_protected(self):
        from hookbrake.firewall import _self_protected_path
        cfg = self._config("/opt/whatever/hb-state")
        self.assertTrue(_self_protected_path("/opt/whatever/hb-state/config.toml", cfg))
        self.assertTrue(_self_protected_path("/opt/whatever/hb-state/state.db", cfg))

    def test_ordinary_paths_are_not_protected(self):
        from hookbrake.firewall import _self_protected_path
        cfg = self._config("/home/agent/.local/state/hookbrake")
        for target in ("/work/repo/src/app.py", "/work/repo/tests/test_app.py", "/tmp/out.log",
                       "/home/agent/projects/hookbrake/README.md"):
            self.assertFalse(_self_protected_path(target, cfg), target)


if __name__ == "__main__":
    unittest.main()
