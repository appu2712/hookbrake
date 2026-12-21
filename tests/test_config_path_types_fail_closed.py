"""A policy path that is present but unusable (directory, dangling link, unreadable file, FIFO) is a broken
config: the guard falls back to the built-in defaults, warns with the path, and keeps denying destructive
commands. An absent path and a link to a valid file stay normal.
Every fixture is checked for its real type/permissions before the CLI runs, so an absent path cannot pass as coverage."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import hookbrake.config as hbconfig

SRC = str(Path(hbconfig.__file__).resolve().parent.parent)
POSIX = os.name != "nt"
NON_ROOT = POSIX and not (hasattr(os, "geteuid") and os.geteuid() == 0)
HOOK_EVENT = json.dumps({"hook_event_name": "PreToolUse", "session_id": "s", "tool_name": "Bash", "tool_input": {"command": "ls"}})


def _make_dir(p):
    os.mkdir(p)
    assert os.path.isdir(p) and not os.path.islink(p)


def _make_dangling(p):
    os.symlink("target-that-does-not-exist.toml", p)
    assert os.path.islink(p) and not os.path.exists(p)


def _make_unreadable(p):
    Path(p).write_text("max_identical_retries = 2\n", encoding="utf-8")
    os.chmod(p, 0)
    assert stat.S_ISREG(os.stat(p, follow_symlinks=False).st_mode) and (os.stat(p).st_mode & 0o777) == 0
    try:
        open(p, "rb").close()
    except OSError:
        return
    raise AssertionError("fixture is still readable")


def _make_fifo(p):
    os.mkfifo(p)
    assert stat.S_ISFIFO(os.stat(p).st_mode)


def _make_link_to_valid(p):
    target = p + ".real"
    Path(target).write_text("max_identical_retries = 2\n", encoding="utf-8")
    os.symlink(os.path.basename(target), p)
    assert os.path.islink(p) and os.path.isfile(p)


def _make_absent(p):
    assert not os.path.lexists(p)


BAD = (
    ("directory", _make_dir, True),
    ("dangling_link", _make_dangling, POSIX),
    ("unreadable_file", _make_unreadable, NON_ROOT),
    ("fifo", _make_fifo, POSIX and hasattr(os, "mkfifo")),
)
GOOD = (("absent", _make_absent), ("link_to_valid_file", _make_link_to_valid))


def _run(home, work, args, stdin=None):
    env = dict(os.environ, HOME=home, USERPROFILE=home, HOOKBRAKE_HOME=os.path.join(home, "hb"))
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", *args], input=stdin, capture_output=True,
                          text=True, env=env, cwd=work, timeout=60)


class TestConfigPathTypes(unittest.TestCase):
    def _fixture(self, scope, maker, home):
        work = os.path.join(home, "work")
        os.makedirs(work)
        os.makedirs(os.path.join(home, "hb"))
        path = os.path.join(work, "hookbrake.toml") if scope == "repo" else os.path.join(home, "hb", "config.toml")
        maker(path)
        return work, path

    def _restore(self, path):
        try:
            if os.path.isfile(path) and not os.path.islink(path):
                os.chmod(path, 0o644)
        except OSError:
            pass

    def test_unusable_policy_path_falls_back_to_the_defaults(self):
        for scope in ("repo", "global"):
            for name, maker, supported in BAD:
                with self.subTest(scope=scope, kind=name):
                    if not supported:
                        self.skipTest(f"{name} not supported on this platform or user")
                    with tempfile.TemporaryDirectory() as home:
                        work, path = self._fixture(scope, maker, home)
                        marker = os.path.join(home, "ran.txt")
                        try:
                            # A policy path that is present but unusable is a broken config: the guard falls
                            # back to the built-in defaults, warns with the path, keeps denying destructive
                            # commands, and lets ordinary work and the wrapped command run.
                            hook = _run(home, work, ["hook", "--harness", "claude"], HOOK_EVENT)
                            self.assertEqual(hook.returncode, 0, hook.stderr)
                            self.assertIn("config-fallback", hook.stderr)
                            self.assertIn(os.path.basename(path), hook.stderr, "the warning must name the file")
                            self.assertNotIn("deny", hook.stdout, "a broken config must not deny ls")
                            danger = _run(home, work, ["hook", "--harness", "claude"],
                                          HOOK_EVENT.replace('"ls"', '"rm -rf /"'))
                            self.assertIn("deny", danger.stdout, "the guard must stay active on the defaults")
                            wrap = _run(home, work, ["wrap", "--", sys.executable, "-c", f"open({marker!r},'w').write('x')"])
                            self.assertEqual(wrap.returncode, 0, wrap.stderr)
                            self.assertIn("config-fallback", wrap.stderr)
                            self.assertTrue(os.path.exists(marker), "the wrapped command runs on the defaults")
                        finally:
                            self._restore(path)

    def test_absent_and_valid_link_stay_normal(self):
        for scope in ("repo", "global"):
            for name, maker in GOOD:
                with self.subTest(scope=scope, kind=name):
                    if name == "link_to_valid_file" and not POSIX:
                        self.skipTest("symlinks not assumed on this platform")
                    with tempfile.TemporaryDirectory() as home:
                        work, path = self._fixture(scope, maker, home)
                        marker = os.path.join(home, "ran.txt")
                        hook = _run(home, work, ["hook", "--harness", "claude"], HOOK_EVENT)
                        self.assertEqual(hook.returncode, 0, hook.stderr)
                        self.assertNotIn("config-fallback", hook.stderr)
                        wrap = _run(home, work, ["wrap", "--", sys.executable, "-c", f"open({marker!r},'w').write('x')"])
                        self.assertEqual(wrap.returncode, 0, wrap.stderr)
                        self.assertTrue(os.path.exists(marker), "wrapped command should run")


if __name__ == "__main__":
    unittest.main()
