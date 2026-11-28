import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hookbrake.cli import main


class TestInstallerHooksShape(unittest.TestCase):
    def _run(self, home, *argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}), redirect_stdout(out), redirect_stderr(err):
            rc = main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_non_object_hooks_gives_clean_error_and_leaves_file(self):
        cases = [(".claude/settings.json", "--claude"), (".gemini/settings.json", "--gemini"), (".cursor/hooks.json", "--cursor")]
        for rel, flag in cases:
            for bad in ([], "x", 5, None):
                with self.subTest(flag=flag, bad=bad), tempfile.TemporaryDirectory() as home:
                    f = Path(home) / rel
                    f.parent.mkdir(parents=True)
                    original = json.dumps({"hooks": bad, "model": "m"})
                    f.write_text(original, encoding="utf-8")
                    rc, _out, err = self._run(home, "install", flag)
                    self.assertEqual(rc, 1)
                    self.assertIn("'hooks'", err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(f.read_text(encoding="utf-8"), original)

    def test_object_hooks_still_installs(self):
        with tempfile.TemporaryDirectory() as home:
            f = Path(home) / ".claude/settings.json"
            f.parent.mkdir(parents=True)
            f.write_text(json.dumps({"hooks": {}, "model": "m"}), encoding="utf-8")
            rc, _out, _err = self._run(home, "install", "--claude")
            self.assertEqual(rc, 0)
            data = json.loads(f.read_text(encoding="utf-8"))
            self.assertEqual(data["model"], "m")
            self.assertIn("PreToolUse", data["hooks"])


if __name__ == "__main__":
    unittest.main()
