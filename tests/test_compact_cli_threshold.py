import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from hookbrake import cli
from hookbrake.config import HookBrakeConfig

SRC = str(Path(__file__).resolve().parent.parent / "src")


def _log(n):
    """A noisy build log of n lines.

    Callers use 400 rather than 150 because at 150 the log is 7,389 characters and its digest is 3,835 - just over half
    the file - so the digest-worth rule (compactor.digest_is_worth_it) passes it through and a test about threshold
    wiring measures nothing. At 400 the log is 19,889 characters and the digest 3,835, which is a real saving.
    """
    return "\n".join(f"line {i} of a noisy build log with some text here" for i in range(n))


class TestCompactCliThresholdFallback(unittest.TestCase):
    """hookbrake compact with --threshold omitted uses the configured threshold.

    Regression tests for the wiring bug where the compact subcommand hardcoded
    a 4,000-character threshold and silently ignored compact_threshold_chars
    in configuration. Default policy itself is unchanged (4,000).
    """

    def _run_compact(self, argv, text, cfg=None):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "out.txt"
            target.write_text(text, encoding="utf-8")
            args = cli.build_parser().parse_args(argv + [str(target)])
            buf = io.StringIO()
            with mock.patch.object(cli, "load_config", return_value=cfg or HookBrakeConfig()):
                with redirect_stdout(buf):
                    rc = cli._handle_compact(args)
            self.assertEqual(rc, 0)
            return buf.getvalue()

    def test_no_flag_keeps_default_4000(self):
        # Threshold wiring: a ~7.5k output compacts once the digest floor is out of the way.
        text = _log(400)
        self.assertGreater(len(text), 4_000)
        out = self._run_compact(["compact"], text, cfg=HookBrakeConfig(digest_min_chars=0))
        self.assertNotEqual(out.rstrip("\n"), text)
        self.assertIn("hookbrake", out)

    def test_no_flag_uses_configured_threshold(self):
        # 230 lines is 11,343 characters: over the 4,000 default and under the 12,000 configured threshold, and big
        # enough that its digest is a real saving, so the only reason it passes through is the threshold wiring this
        # test is about.
        text = _log(230)
        cfg = HookBrakeConfig(compact_threshold_chars=12_000)
        self.assertTrue(4_000 < len(text) <= 12_000)
        out = self._run_compact(["compact"], text, cfg=cfg)
        self.assertEqual(out.rstrip("\n"), text)

    def test_explicit_flag_overrides_configured_threshold(self):
        text = _log(400)
        cfg = HookBrakeConfig(compact_threshold_chars=12_000, digest_min_chars=0)
        out = self._run_compact(["compact", "--threshold", "4000"], text, cfg=cfg)
        self.assertNotEqual(out.rstrip("\n"), text)
        self.assertIn("hookbrake", out)

    def test_configured_threshold_still_compacts_above_it(self):
        # 800 lines is 39,777 characters. The digest budget scales with the threshold, so at a 12,000-character
        # threshold the digest is about 18,000 - under half of this log and a real saving, which is what lets the test
        # measure the threshold wiring rather than the digest-worth rule.
        text = _log(800)
        cfg = HookBrakeConfig(compact_threshold_chars=12_000)
        self.assertGreater(len(text), 12_000)
        out = self._run_compact(["compact"], text, cfg=cfg)
        self.assertNotEqual(out.rstrip("\n"), text)
        self.assertIn("hookbrake", out)


@unittest.skipUnless(os.name == "posix", "runs the CLI as a subprocess")
class TestCompactCliThresholdEndToEnd(unittest.TestCase):
    """The same wiring through a real global config file, no mocking."""

    def _run_cli(self, home, work, argv, target_text, config_body="compact_threshold_chars = 12000\ndigest_min_chars = 0\n"):
        hb = Path(home) / "hb"
        hb.mkdir(parents=True, exist_ok=True)
        (hb / "config.toml").write_text(config_body, encoding="utf-8")
        target = Path(work) / "out.txt"
        target.write_text(target_text, encoding="utf-8")
        env = dict(os.environ, HOME=home, USERPROFILE=home, HOOKBRAKE_HOME=str(hb))
        env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
        return subprocess.run(
            [sys.executable, "-m", "hookbrake.cli"] + argv + [str(target)],
            cwd=work, env=env, capture_output=True, text=True,
        )

    def test_global_config_threshold_used_when_flag_omitted(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            text = _log(230)
            p = self._run_cli(home, work, ["compact"], text)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.rstrip("\n"), text)

    def test_flag_overrides_global_config(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            text = _log(400)
            p = self._run_cli(home, work, ["compact", "--threshold", "4000"], text)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotEqual(p.stdout.rstrip("\n"), text)
            self.assertIn("hookbrake", p.stdout)

    def test_no_config_anywhere_still_defaults_to_4000(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            text = _log(400)
            p = self._run_cli(home, work, ["compact"], text, config_body="digest_min_chars = 0\n")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotEqual(p.stdout.rstrip("\n"), text)
            self.assertIn("hookbrake", p.stdout)


if __name__ == "__main__":
    unittest.main()
