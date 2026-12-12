"""The digest size floor applies on every path that compacts, not only `hookbrake wrap`.

The rule: an output shorter than `digest_min_chars` (default 10,000 characters) passes through
untouched, because a digest that small hides the failure detail the agent then has to re-read.
0.5.2 applied it only in `wrap`; the hook path and `hookbrake compact` ignored it.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from hookbrake import cli
from hookbrake.config import HookBrakeConfig

# A pytest-style log long enough to compact at the 2,500-character threshold and short enough
# to sit under the 10,000-character floor.
SMALL_LOG = "collected 120 items\n" + "\n".join(
    "tests/test_mod.py::test_%03d PASSED" % i for i in range(120)
) + "\n120 passed in 0.41s\n"
# Comfortably over the floor.
BIG_LOG = "collected 400 items\n" + "\n".join(
    "tests/test_mod.py::test_%03d PASSED" % i for i in range(400)
) + "\n400 passed in 1.21s\n"


def _hook(home, event):
    env = {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
            redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["hook"])
    return code, out.getvalue(), err.getvalue()


def _post(output, cwd):
    return {"hook_event_name": "PostToolUse", "session_id": "floor", "tool_name": "Bash",
            "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": output}, "cwd": cwd}


class FloorOnEveryPath(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.cwd = Path(self.tmp.name) / "proj"
        self.cwd.mkdir()
        self.assertLess(len(SMALL_LOG), 10_000)
        self.assertGreater(len(SMALL_LOG), 2_500)
        self.assertGreater(len(BIG_LOG), 10_000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_hook_path_leaves_output_under_the_floor_untouched(self):
        code, out, err = _hook(self.home, _post(SMALL_LOG, str(self.cwd)))
        self.assertEqual(code, 0)
        self.assertNotIn("Compacted output", out + err, out + err)
        self.assertNotIn("hookbrake: compacted", out + err)

    def test_hook_path_still_compacts_output_over_the_floor(self):
        code, out, err = _hook(self.home, _post(BIG_LOG, str(self.cwd)))
        self.assertEqual(code, 0)
        self.assertIn("Compacted output", out + err)

    def test_compact_command_leaves_output_under_the_floor_untouched(self):
        target = Path(self.tmp.name) / "small.log"
        target.write_text(SMALL_LOG, encoding="utf-8")
        args = cli.build_parser().parse_args(["compact", str(target)])
        buf = io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=HookBrakeConfig()):
            with redirect_stdout(buf):
                rc = cli._handle_compact(args)
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().rstrip("\n"), SMALL_LOG.rstrip("\n"))

    def test_compact_command_compacts_over_the_floor(self):
        target = Path(self.tmp.name) / "big.log"
        target.write_text(BIG_LOG, encoding="utf-8")
        args = cli.build_parser().parse_args(["compact", str(target)])
        buf = io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=HookBrakeConfig()):
            with redirect_stdout(buf):
                rc = cli._handle_compact(args)
        self.assertEqual(rc, 0)
        self.assertNotEqual(buf.getvalue().rstrip("\n"), BIG_LOG.rstrip("\n"))

    def test_floor_at_zero_restores_compaction_on_the_hook_path(self):
        (self.home / "config.toml").write_text("digest_min_chars = 0\n", encoding="utf-8")
        code, out, err = _hook(self.home, _post(SMALL_LOG, str(self.cwd)))
        self.assertEqual(code, 0)
        self.assertIn("Compacted output", out + err)

    def test_wrap_path_leaves_the_same_output_untouched(self):
        """End to end: the same short log through `hookbrake wrap` comes back unchanged."""
        import subprocess
        src = str(Path(__file__).resolve().parent.parent / "src")
        env = dict(os.environ, HOOKBRAKE_HOME=str(self.home), PYTHONPATH=src, HOOKBRAKE_DISABLE="")
        script = "import sys; sys.stdout.write(%r)" % SMALL_LOG
        p = subprocess.run([sys.executable, "-m", "hookbrake.cli", "wrap", "--", sys.executable, "-c", script],
                           capture_output=True, text=True, env=env, cwd=str(self.cwd), timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        self.assertNotIn("compacted", p.stdout.lower())
        self.assertIn("120 passed", p.stdout)


class LatencySwitch(unittest.TestCase):
    """`latency` is a real switch now, and it is off by default like every other optional feature."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.cwd = Path(self.tmp.name) / "proj"
        self.cwd.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_off_by_default_writes_nothing(self):
        _hook(self.home, _post("ok\n", str(self.cwd)))
        self.assertFalse((self.home / "latency.log").exists())

    def test_switch_on_records_a_line(self):
        (self.home / "config.toml").write_text("latency_log = true\n", encoding="utf-8")
        _hook(self.home, _post("ok\n", str(self.cwd)))
        log = self.home / "latency.log"
        self.assertTrue(log.exists())
        self.assertTrue(log.read_text(encoding="utf-8").strip())

    def test_feature_is_listed_as_a_switch_not_a_command(self):
        from hookbrake.configui import features_table
        line = next(l for l in features_table(HookBrakeConfig()).splitlines() if l.strip().startswith("latency "))
        self.assertIn("off", line)
        self.assertNotIn("command", line)

    def test_recovery_pointer_is_a_settable_key(self):
        from hookbrake import configui
        self.assertIn("recovery_pointer", configui.known_keys())
        self.assertEqual(configui.parse_value("recovery_pointer", "handle"), "handle")
        with self.assertRaises(configui.ConfigUIError):
            configui.parse_value("recovery_pointer", "sometimes")


if __name__ == "__main__":
    unittest.main()
