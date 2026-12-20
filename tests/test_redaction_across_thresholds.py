"""Redaction is matched whether or not compaction fires.

Regression coverage for the wrap pipeline order (redact_secrets THEN
compact_output, as in wrapper.run_wrapped_command): a secret in tool output is
redacted identically below and above the compaction threshold, and the redaction
token survives compaction unmangled. Uses an obviously synthetic Google-shaped
canary (not a real credential).
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")

from hookbrake.compactor import compact_output
from hookbrake.redactor import redact_secrets

CANARY = "AIzaSyCANARY000000000000000000000000000"  # obviously fake; 35 chars after AIza
TOKEN_RE = re.compile(r"<REDACTED:GOOGLE_API_KEY:[0-9a-f]{6}>")


def _wrap_pipeline(text, threshold):
    """Same order as wrapper.run_wrapped_command: redact, then compact."""
    red = redact_secrets(text)
    comp = compact_output(red.text, threshold_chars=threshold)
    return red, comp


class TestRedactionAcrossThresholds(unittest.TestCase):
    def test_canary_shape_matches_pattern(self):
        # guard the fixture itself: the canary must match the GOOGLE_API_KEY pattern
        self.assertRegex(CANARY, r"\bAIza[0-9A-Za-z_-]{35}\b")

    def test_below_threshold_redacts_without_compacting(self):
        text = "hello\n" + CANARY + "\n"
        red, comp = _wrap_pipeline(text, threshold=4_000)
        self.assertEqual(red.count, 1)
        self.assertIn("GOOGLE_API_KEY", red.types_found)
        self.assertNotIn(CANARY, comp.text)
        self.assertEqual(comp.text, red.text)  # below threshold: no compaction
        self.assertRegex(comp.text, TOKEN_RE)

    def test_above_threshold_redacts_and_compacts(self):
        pad = "\n".join(f"log line {i} of a noisy build log with some text" for i in range(150))
        text = pad + "\n" + CANARY + "\n"
        self.assertGreater(len(text), 4_000)
        red, comp = _wrap_pipeline(text, threshold=4_000)
        self.assertEqual(red.count, 1)
        self.assertLess(len(comp.text), len(text))  # compaction fired
        self.assertNotIn(CANARY, comp.text)          # secret never reaches output
        self.assertRegex(comp.text, TOKEN_RE)        # token survives compaction


class TestRealOutputInterleavedSecret(unittest.TestCase):
    """Real recorded gcc build output with a fake canary interleaved, through the
    real `wrap` CLI. Product contract encoded here:
    - the secret NEVER appears in stdout or stderr;
    - the "Redacted N secret(s)" notice is written to wrap's stderr (observed:
      the Gemini CLI adapter in development runs forwarded wrap's stderr into
      model-visible context; other adapters were not observed);
    - build-error needles survive compaction;
    - whether the redaction TOKEN LINE itself survives compaction is
      shape-dependent (it is not a failure-looking line): DOCUMENTED behavior.
      The redaction location stays recoverable from the raw-log artifact.
    """

    FIXTURE = Path(__file__).resolve().parent / "fixtures" / "build_gcc_interleaved_canary.txt"

    def test_redact_compact_through_real_cli(self):
        text = self.FIXTURE.read_text(encoding='utf-8')
        self.assertGreater(len(text), 4_000)
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "hb-home"
            home.mkdir()
            # Pinned: this test reads the artifact by its filesystem path, so it asks for the path mode explicitly.
            (home / "config.toml").write_text('recovery_pointer = "path"\n', encoding="utf-8")
            cmdfile = Path(d) / "cmd.sh"
            cmdfile.write_text(f"cat '{self.FIXTURE}'" + chr(10), encoding="utf-8")
            env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home))
            p = subprocess.run(
                [sys.executable, "-c", "import sys; from hookbrake.cli import main; sys.exit(main())",
                 "wrap", "--cmd-file", str(cmdfile)],
                capture_output=True, text=True, env=env, timeout=60,
            )
            self.assertEqual(p.returncode, 0, p.stderr[:500])
            self.assertNotIn(CANARY, p.stdout)
            self.assertNotIn(CANARY, p.stderr)
            self.assertIn("Redacted 1 secret(s)", p.stderr)     # the notice contract
            self.assertIn("error:", p.stdout)                    # build evidence kept
            self.assertLess(len(p.stdout), len(text))            # compaction fired
            m = re.search(r"raw log: (\S+?)\]?[\r\n]", p.stdout)
            self.assertIsNotNone(m, "recovery pointer missing")
            self.assertRegex(Path(m.group(1)).read_text(encoding='utf-8'), TOKEN_RE)


if __name__ == "__main__":
    unittest.main()
