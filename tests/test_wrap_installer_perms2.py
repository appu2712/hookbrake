import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hookbrake import cli
from hookbrake.compactor import compact_output
from hookbrake.installer import _is_hookbrake_command, install_hooks
from hookbrake.state import StateStore


class TestInstallerMatch(unittest.TestCase):
    def test_matches_own_commands(self):
        for c in ('"/usr/bin/python3" -m hookbrake.cli hook --harness claude',
                  "hookbrake hook --harness claude", "/opt/bin/hookbrake hook", "python -m hookbrake hook"):
            self.assertTrue(_is_hookbrake_command(c), c)

    def test_ignores_unrelated(self):
        for c in ("/home/me/hookbrake-notes/log.sh", "echo hookbrake", "cd ~/code/hookbrake && make lint",
                  "my-hookbrake-wrapper.sh --run", "notify-send hookbrake hook-done"):
            self.assertFalse(_is_hookbrake_command(c), c)

    def test_uninstall_keeps_user_hooks_with_hookbrake_in_path(self):
        import json
        with tempfile.TemporaryDirectory() as h:
            home = Path(h)
            s = home / ".claude" / "settings.json"
            s.parent.mkdir(parents=True)
            user_hook = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/home/me/hookbrake-notes/log.sh"}]}
            s.write_text(json.dumps({"hooks": {"PreToolUse": [user_hook]}}))
            install_hooks(claude=True, home_override=home)
            install_hooks(claude=True, uninstall=True, home_override=home)
            data = json.loads(s.read_text(encoding="utf-8"))
            self.assertEqual(data["hooks"]["PreToolUse"], [user_hook])
            self.assertNotIn("PostToolUse", data["hooks"])


class TestWrapSession(unittest.TestCase):
    def test_default_session_differs_per_cwd_and_ci_run(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            env = {k: "" for k in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "CI_PIPELINE_ID", "BUILD_ID", "BUILDKITE_BUILD_ID")}
            with mock.patch.dict(os.environ, env):
                cwd0 = os.getcwd()
                try:
                    os.chdir(a); sa = cli._default_wrap_session()
                    os.chdir(b); sb = cli._default_wrap_session()
                finally:
                    os.chdir(cwd0)
                self.assertNotEqual(sa, sb)
                with mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "1"}):
                    s1 = cli._default_wrap_session()
                with mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "2"}):
                    s2 = cli._default_wrap_session()
                self.assertNotEqual(s1, s2)


@unittest.skipUnless(os.name == "posix", "POSIX only")
class TestPreexistingDirPerms(unittest.TestCase):
    def test_db_wal_shm_private_and_existing_dir_untouched(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "hb"
            d.mkdir()
            os.chmod(d, 0o755)
            old = os.umask(0o022)
            try:
                store = StateStore(d / "state.db")
                store.record_metric("s", "x")
                # legacy 0644 db from an older version is tightened on next open
                os.chmod(d / "state.db", 0o644)
                StateStore(d / "state.db")
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o755)
            for suf in ("", "-wal", "-shm"):
                f = Path(str(d / "state.db") + suf)
                if f.exists():
                    self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600, f.name)

    def test_artifact_file_private_in_preexisting_dir(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "art"
            d.mkdir()
            os.chmod(d, 0o755)
            old = os.umask(0o022)
            try:
                r = compact_output("x\n" * 5000, threshold_chars=100, artifacts_dir=d)
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(r.artifact_path.stat().st_mode), 0o600)


class TestUpgradeMigration(unittest.TestCase):
    def test_reinstall_rewrites_old_gemini_timeout_5_to_5000_and_keeps_foreign_hooks(self):
        import json, tempfile
        from pathlib import Path
        from hookbrake.installer import install_hooks
        with tempfile.TemporaryDirectory() as h:
            gp = Path(h) / ".gemini" / "settings.json"
            gp.parent.mkdir(parents=True)
            old = {"theme": "x", "hooks": {"BeforeTool": [
                {"matcher": ".*", "hooks": [{"type": "command", "command": "python3 -m hookbrake hook --harness gemini", "timeout": 5}]},
                {"matcher": "shell", "hooks": [{"type": "command", "command": "/opt/corp/audit.sh", "timeout": 30000}]}]}}
            gp.write_text(json.dumps(old))
            install_hooks(gemini=True, home_override=Path(h))
            new = json.loads(gp.read_text(encoding="utf-8"))
            self.assertEqual(new["theme"], "x")
            bt = new["hooks"]["BeforeTool"]
            hb = [e for e in bt for x in e["hooks"] if "hookbrake" in x["command"]]
            self.assertEqual(len(hb), 1, "exactly one hookbrake entry after upgrade")
            self.assertEqual(hb[0]["hooks"][0]["timeout"], 5000)
            self.assertTrue(any(x["command"] == "/opt/corp/audit.sh" for e in bt for x in e["hooks"]))


if __name__ == "__main__":
    unittest.main()


class TestInstallerPrecision(unittest.TestCase):
    def test_other_hookbrake_subcommands_and_text_not_matched(self):
        for c in ('"/usr/bin/python3" -m hookbrake.cli audit', "hookbrake stats --json",
                  "echo hookbrake hook", "echo 'hookbrake hook done'", "ls && hookbrake hook"):
            self.assertFalse(_is_hookbrake_command(c), c)

    def test_mixed_entry_keeps_foreign_hook(self):
        import json
        with tempfile.TemporaryDirectory() as h:
            home = Path(h)
            s = home / ".claude" / "settings.json"
            s.parent.mkdir(parents=True)
            foreign = {"type": "command", "command": "/usr/local/bin/audit-log"}
            ours = {"type": "command", "command": '"/usr/bin/python3" -m hookbrake.cli hook --harness claude'}
            s.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [foreign, ours]}]}}))
            install_hooks(claude=True, uninstall=True, home_override=home)
            data = json.loads(s.read_text(encoding="utf-8"))
            self.assertEqual(data["hooks"]["PreToolUse"], [{"matcher": ".*", "hooks": [foreign]}])


@unittest.skipUnless(os.name == "posix", "POSIX only")
class TestLegacyArtifactTightened(unittest.TestCase):
    def test_existing_0644_artifact_file_is_tightened(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            text = "y\n" * 5000
            r = compact_output(text, threshold_chars=100, artifacts_dir=d)
            os.chmod(r.artifact_path, 0o644)
            r2 = compact_output(text, threshold_chars=100, artifacts_dir=d)
            self.assertEqual(stat.S_IMODE(r2.artifact_path.stat().st_mode), 0o600)


class TestHookTimeoutUnits(unittest.TestCase):
    def test_claude_seconds_gemini_milliseconds(self):
        import json, tempfile
        from pathlib import Path
        from hookbrake.installer import install_hooks
        with tempfile.TemporaryDirectory() as h:
            install_hooks(claude=True, gemini=True, home_override=Path(h))
            c = json.loads((Path(h) / ".claude" / "settings.json").read_text(encoding="utf-8"))
            g = json.loads((Path(h) / ".gemini" / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(c["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"], 5)
            self.assertEqual(g["hooks"]["BeforeTool"][0]["hooks"][0]["timeout"], 5000)
