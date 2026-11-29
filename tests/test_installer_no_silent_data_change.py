import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hookbrake.cli import main

TARGETS = [
    (".claude/settings.json", "--claude", ["PreToolUse", "PostToolUse"]),
    (".gemini/settings.json", "--gemini", ["BeforeTool", "AfterTool"]),
    (".cursor/hooks.json", "--cursor", ["beforeShellExecution", "afterShellExecution"]),
]


class TestInstallerNoSilentDataChange(unittest.TestCase):
    def _run(self, home, *argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}), redirect_stdout(out), redirect_stderr(err):
            rc = main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def _setup(self, home, rel, content):
        f = Path(home) / rel
        f.parent.mkdir(parents=True)
        f.write_bytes(content)
        return f

    def test_non_list_event_value_is_an_error_and_bytes_are_preserved(self):
        for rel, flag, events in TARGETS:
            for ev in events:
                for bad in ({"x": 1}, "text", 7, None):
                    for uninstall in (False, True):
                        with self.subTest(flag=flag, ev=ev, bad=bad, uninstall=uninstall), tempfile.TemporaryDirectory() as home:
                            original = json.dumps({"model": "m", "hooks": {ev: bad}}).encode("utf-8")
                            f = self._setup(home, rel, original)
                            argv = ["install", flag] + (["--uninstall"] if uninstall else [])
                            rc, _out, err = self._run(home, *argv)
                            self.assertEqual(rc, 1)
                            self.assertIn(f"hooks.{ev}", err)
                            self.assertNotIn("Traceback", err)
                            self.assertEqual(f.read_bytes(), original)

    def test_invalid_utf8_is_an_error_and_bytes_are_preserved(self):
        for rel, flag, _events in TARGETS:
            for uninstall in (False, True):
                with self.subTest(flag=flag, uninstall=uninstall), tempfile.TemporaryDirectory() as home:
                    original = b'{"model": "\xff\xfe", "hooks": {}}'
                    f = self._setup(home, rel, original)
                    argv = ["install", flag] + (["--uninstall"] if uninstall else [])
                    rc, _out, err = self._run(home, *argv)
                    self.assertEqual(rc, 1)
                    self.assertIn("not valid UTF-8", err)
                    self.assertEqual(f.read_bytes(), original)

    def test_valid_settings_still_install_with_bom_and_list_events(self):
        for rel, flag, events in TARGETS:
            with self.subTest(flag=flag), tempfile.TemporaryDirectory() as home:
                original = b"\xef\xbb\xbf" + json.dumps({"model": "m", "hooks": {events[0]: []}}).encode("utf-8")
                f = self._setup(home, rel, original)
                rc, _out, _err = self._run(home, "install", flag)
                self.assertEqual(rc, 0)
                data = json.loads(f.read_text(encoding="utf-8"))
                self.assertEqual(data.get("model"), "m")
                self.assertTrue(data["hooks"][events[0]])


if __name__ == "__main__":
    unittest.main()
