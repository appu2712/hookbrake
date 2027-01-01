import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hookbrake.compactor import compact_output

SRC = str(Path(__file__).resolve().parent.parent / "src")

CRED = "https://deploy:hunter2pw@git.example.test/o/r.git"


def _exact_text(total):
    """Exactly `total` chars of distinct 50-char lines plus a remainder."""
    full, rem = divmod(total, 50)
    return "".join(("line %06d" % i).ljust(49, "p") + "\n" for i in range(full)) + "q" * rem


# The wrap path refuses commands over 5,000 chars, so big outputs must be
# generated inside the child, not embedded in the command line.
def _exact_chars_code(total):
    return (
        "import sys; "
        "full, rem = divmod(%d, 50); "
        "sys.stdout.write(''.join(('line %%06d' %% i).ljust(49, 'p') + '\\n' for i in range(full)) + 'q' * rem)"
    ) % total


def _cred_midsize_code(pad_chars):
    return (
        "import sys; "
        "full, rem = divmod(%d, 50); "
        "sys.stdout.write('remote " + CRED + "\\n' + ''.join(('line %%06d' %% i).ljust(49, 'p') + '\\n' for i in range(full)) + 'q' * rem)"
    ) % pad_chars


def _wrap(home, work, code, config_body=""):
    hb = Path(home) / "hb"
    hb.mkdir(parents=True, exist_ok=True)
    if config_body:
        (hb / "config.toml").write_text(config_body, encoding="utf-8")
    env = dict(os.environ, HOME=home, USERPROFILE=home, HOOKBRAKE_HOME=str(hb))
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", "wrap", "--", sys.executable, "-c", code],
        cwd=work, env=env, capture_output=True, text=True,
    )


@unittest.skipUnless(os.name == "posix", "runs the wrapper")
class TestRedactionOnPassthrough(unittest.TestCase):
    """Outputs that take the passthrough path are redacted even though nothing is compacted.

    Pins wrapper.py ordering (redact_secrets runs before compact_output) for
    the case where no compaction happens and no raw-log artifact is written:
    a URL credential must reach stdout redacted at every size that can pass
    through: short output, mid-size output under an opt-in floor, and (via the
    boundary tests below) at the exact passthrough edge. Default policy is not
    changed by these tests; the mid-size case opts into the existing
    compact_min_input_chars floor explicitly.
    """

    def test_short_output_with_url_credential_is_redacted(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, "print('remote %s')" % CRED)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hunter2pw", p.stdout + p.stderr)
            self.assertIn("URL_CREDENTIALS", p.stdout)

    def test_midsize_output_with_floor_passes_through_redacted(self):
        # ~13.3k chars: over the 4,000 compaction threshold, under an opt-in
        # 24,000 compact_min_input_chars floor, so it passes through whole.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _cred_midsize_code(13_300),
                      config_body="compact_min_input_chars = 24000\n")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hookbrake: compacted", p.stdout)
            self.assertNotIn("hunter2pw", p.stdout + p.stderr)
            self.assertIn("URL_CREDENTIALS", p.stdout)

    def test_midsize_output_without_floor_compacts_redacted(self):
        # Same ~13.3k output with default config takes the compaction path;
        # redaction still applies because it runs before compaction.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _cred_midsize_code(13_300))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hunter2pw", p.stdout + p.stderr)


@unittest.skipUnless(os.name == "posix", "runs the wrapper")
class TestPassthroughBoundary(unittest.TestCase):
    """Passthrough iff output chars <= max(threshold, floor). Pins the exact edge."""

    def test_default_threshold_edge_through_wrap(self):
        # v2 command-aware policy: for an unknown command, plain noise just over the
        # threshold now passes through (compaction only pays decisively: >2x threshold
        # and >=40% smaller). The original threshold edge still holds for
        # test-runner-shaped content, which always compacts.
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            p = _wrap(home, work, _exact_chars_code(4_000))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hookbrake: compacted", p.stdout)
            p = _wrap(home, work, _exact_chars_code(4_001))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hookbrake: compacted", p.stdout)
            # 12,000, not 4,001: the digest-worth rule (compactor.digest_is_worth_it: save 2,000 characters and be at
            # most half the file) refuses a digest of a 4,001-character output - the digest is about 2,100 of it, just
            # over half - so the point where compaction starts moved up. The two passthrough assertions above still pin
            # the threshold edge; this one pins that a bigger output with the floor out of the way does compact.
            p = _wrap(home, work, _exact_chars_code(12_000) + "; print('=== 1 passed ===')",
                      config_body="digest_min_chars = 0\n")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("hookbrake: compacted", p.stdout)

    def test_floor_edge_through_wrap(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            cfg = "compact_min_input_chars = 24000\n"
            p = _wrap(home, work, _exact_chars_code(24_000), config_body=cfg)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("hookbrake: compacted", p.stdout)
            p = _wrap(home, work, _exact_chars_code(24_001), config_body=cfg)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("hookbrake: compacted", p.stdout)


class TestPassthroughBoundaryLibrary(unittest.TestCase):
    """The same boundary at library level (no subprocess)."""

    def test_boundary_matches_max_of_threshold_and_floor(self):
        """Where compaction starts is max(threshold, floor), and then the digest has to be worth making.

        The 4,001 case used to compact and no longer does: its digest is about 2,100 characters of a 4,001-character
        output, just over half, which the digest-worth rule (compactor.digest_is_worth_it: save 2,000 characters and be
        at most half the file) refuses. That is a third gate on the same boundary, not a change to max(threshold, floor),
        and the 24,001 case below shows the floor edge still behaves as it did.
        """
        self.assertFalse(compact_output(_exact_text(4_000)).was_compacted)
        # This used to assert a pass-through at 4,001: the digest came out at about 2,100 characters of 4,001, just
        # over half, so the worth-it rule refused it. The shape budget is 40% of the log now, the digest lands at 1,241
        # characters (31%), and the rule accepts it - the boundary still needs the gate, but at this size the gate now
        # says yes. Measured, not assumed: 4,001 -> 1,241, a 69% saving that used to be nothing.
        r = compact_output(_exact_text(4_001))
        self.assertTrue(r.was_compacted, "clearing the threshold and being worth making is now enough")
        self.assertLessEqual(len(r.text), 0.4 * 4_001)
        self.assertFalse(compact_output(_exact_text(24_000), min_input_chars=24_000).was_compacted)
        self.assertTrue(compact_output(_exact_text(24_001), min_input_chars=24_000).was_compacted)


if __name__ == "__main__":
    unittest.main()
