"""Recovery route: the model-visible "raw log:" pointer must let an agent
recover the collapsed content BYTE-EXACTLY, except redacted values.

Runs the real `hookbrake wrap --cmd-file` CLI in a subprocess (agent-like
shell), the same path the Gemini/Claude hooks drive, against a real recorded
noisy pytest output with a fake canary appended.

Permissions/path limits documented by these assertions:
- the artifact lives under HOOKBRAKE_HOME/artifacts as <hash>.log, mode 0600
  (readable by the local user only);
- the pointer in model-visible text is the ABSOLUTE PATH (it exposes local
  filesystem layout; that is the current recovery mechanism, see
  docs/PRIVACY-HANDLE-ASSESSMENT.md for the opt-in alternative);
- the artifact is POST-REDACTION: redacted values are not recoverable, by
  design; everything else must round-trip byte-exactly;
- recovery requires local read access to the pointer path.
"""
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")
FIX = Path(__file__).resolve().parent / "fixtures"
CANARY = "AIzaSyCANARY000000000000000000000000000"  # obviously fake
TOKEN_RE = re.compile(r"<REDACTED:GOOGLE_API_KEY:[0-9a-f]{6}>")


class TestWrapRecovery(unittest.TestCase):
    def test_byte_exact_recovery_except_redacted(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "hb-home"
            home.mkdir()
            # Pinned: this test reads the pointer's filesystem path, which only the path mode prints. The default is
            # "handle" since the sixth directive; the handle route has its own coverage in test_artifact_retrieval.
            (home / "config.toml").write_text('recovery_pointer = "path"\n', encoding="utf-8")
            fixture = FIX / "noisy_pytest_1fail59pass.txt"
            expected_raw = fixture.read_text(encoding='utf-8') + f"export key={CANARY}\n"
            self.assertGreater(len(expected_raw), 4_000)  # compaction must fire
            cmdfile = Path(d) / "cmd.sh"
            cmdfile.write_text(f"cat '{fixture}'\necho 'export key={CANARY}'\n", encoding="utf-8")
            # The mode is pinned: these goldens assert the hold-mode contract (the wrapper normalises the trailing newline),
            # and an inherited HOOKBRAKE_WRAP_MODE=stream in the developer's shell silently changed what was under test.
            env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home),
                       **{"HOOKBRAKE_DIGEST_MIN_CHARS": "0", "HOOKBRAKE_WRAP_MODE": "hold"})
            p = subprocess.run(
                [sys.executable, "-c", "import sys; from hookbrake.cli import main; sys.exit(main())", "wrap", "--cmd-file", str(cmdfile)],
                capture_output=True, text=True, env=env, timeout=60,
            )
            self.assertEqual(p.returncode, 0, p.stderr[:500])
            # model-visible output is compacted and redacted
            self.assertNotIn(CANARY, p.stdout)
            self.assertNotIn("test_blueprint_specific_error_handling PASSED", p.stdout)
            self.assertIn("test_empty_name_not_allowed", p.stdout)  # failure needle kept
            # recovery pointer present, absolute, under HOOKBRAKE_HOME/artifacts
            # the pointer may now end the stream, because no trailing newline is appended after it
            m = re.search(r"raw log: (\S+?)\]?(?:[\r\n]|$)", p.stdout)
            self.assertIsNotNone(m, "recovery pointer missing from model-visible output")
            raw_path = Path(m.group(1))
            self.assertTrue(raw_path.is_absolute())
            self.assertEqual(raw_path.parent, home / "artifacts")
            if os.name == "posix":  # mode bits are POSIX-only; skip elsewhere
                self.assertEqual(stat.S_IMODE(raw_path.stat().st_mode), 0o600)
            recovered = raw_path.read_text(encoding='utf-8')
            # redacted value is not recoverable, by design
            self.assertNotIn(CANARY, recovered)
            token = TOKEN_RE.search(recovered)
            self.assertIsNotNone(token, "redaction token missing from artifact")
            # everything else round-trips byte-exactly
            self.assertEqual(recovered.replace(token.group(0), CANARY), expected_raw)
            # the recoverability invariant: collapsed passing items are in the raw log
            self.assertIn("test_blueprint_specific_error_handling PASSED", recovered)


if __name__ == "__main__":
    unittest.main()
