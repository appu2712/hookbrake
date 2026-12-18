"""The artifact writer's safety contract (compactor._write_artifact).

- mode 0600 from creation (explicit at open, immune to umask);
- crash safety: the final name appears only via an atomic link of a fully
  written temp file, so a reader never sees a partial artifact;
- no clobber: an existing file at the content-derived name is never
  overwritten - identical content is reused (concurrent same-id write),
  different content (hash-prefix collision or plant) makes the write fail
  safe: nothing is written and the caller advertises "full output could not
  be saved" instead of pointing at foreign content;
- a symlink planted at the final name is never written through.
"""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hookbrake.compactor import _write_artifact, compact_output


class TestArtifactWriter(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_mode_0600_from_creation_despite_umask(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.umask(0)  # prove the mode is explicit, not umask luck
            try:
                path = _write_artifact("payload\n", Path(d) / "artifacts")
            finally:
                os.umask(old)
            self.assertIsNotNone(path)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_identical_content_is_reused_not_rewritten(self):
        with tempfile.TemporaryDirectory() as d:
            art = Path(d) / "artifacts"
            p1 = _write_artifact("same\n", art)
            before = p1.read_bytes()
            p2 = _write_artifact("same\n", art)
            self.assertEqual(p1, p2)
            self.assertEqual(p2.read_bytes(), before)

    def test_identical_content_with_crlf_is_reused_too(self):
        # A Windows log carries CRLF. The reuse path reads the existing file back to compare it, and a text-mode fd
        # translates CRLF to LF, so the comparison failed and the second save of the same output was refused - the raw
        # log was lost on exactly the runs that repeat, which is when a harness needs it most. "same\n" above cannot
        # catch that: it has no CRLF to translate.
        with tempfile.TemporaryDirectory() as d:
            art = Path(d) / "artifacts"
            text = "line one\r\nline two\r\n"
            p1 = _write_artifact(text, art)
            self.assertIsNotNone(p1)
            p2 = _write_artifact(text, art)
            self.assertEqual(p1, p2, "the second save of identical content must reuse the file, not refuse it")
            self.assertEqual(p2.read_bytes(), text.encode("utf-8"))

    def test_different_content_at_id_is_never_clobbered(self):
        with tempfile.TemporaryDirectory() as d:
            art = Path(d) / "artifacts"
            p1 = _write_artifact("genuine output\n", art)
            p1.write_bytes(b"PLANTED DIFFERENT CONTENT")
            result = _write_artifact("genuine output\n", art)
            self.assertIsNone(result, "write over different content must fail safe")
            self.assertEqual(p1.read_bytes(), b"PLANTED DIFFERENT CONTENT")

    def test_compactor_advertises_not_saved_on_id_collision(self):
        text = "\n".join(f"log line {i} with some ordinary build noise here" for i in range(150))
        with tempfile.TemporaryDirectory() as d:
            art = Path(d) / "artifacts"
            first = compact_output(text, threshold_chars=4_000, artifacts_dir=art)
            first.artifact_path.write_bytes(b"PLANTED")
            second = compact_output(text, threshold_chars=4_000, artifacts_dir=art)
            self.assertIsNone(second.artifact_path)
            self.assertIn("full output could not be saved", second.text)
            self.assertEqual((art / first.artifact_path.name).read_bytes(), b"PLANTED")

    def test_hardlink_unsupported_fails_safe(self):
        # filesystems without hard-link support (some network/FAT mounts): os.link raises
        # OSError (EPERM/ENOTSUP) and the write must fail safe - no final file, no raise,
        # no partial content advertised. Documented in docs/ARTIFACT-RETRIEVAL-DESIGN.md.
        # CHANGED: the write no longer fails safe on such a filesystem, it completes. Returning None meant every
        # compaction on a Windows host without hard-link support said "full output could not be saved" and lost the raw
        # log, which is the guarantee the pointer exists to make. The fallback keeps what the hard link was for: the
        # final name is never partial (the bytes are complete in the temp before the rename) and an existing name is
        # not overwritten.
        with tempfile.TemporaryDirectory() as d:
            art = Path(d) / "artifacts"
            with mock.patch("hookbrake.compactor.os.link",
                            side_effect=OSError(1, "Operation not permitted")):
                result = _write_artifact("payload\n", art)
            self.assertIsNotNone(result, "the raw log must still be saved where hard links are unavailable")
            self.assertEqual(result.read_text(encoding="utf-8"), "payload\n")
            self.assertEqual([p.name for p in art.iterdir()], [result.name], "no orphan temp file should remain")

    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_symlink_at_final_name_not_written_through(self):
        with tempfile.TemporaryDirectory() as d:
            art = Path(d) / "artifacts"
            victim = Path(d) / "victim.txt"
            victim.write_bytes(b"VICTIM")
            p1 = _write_artifact("payload\n", art)
            p1.unlink()
            os.symlink(victim, p1)
            result = _write_artifact("payload\n", art)
            self.assertIsNone(result, "a symlink at the final name must fail safe")
            self.assertEqual(victim.read_bytes(), b"VICTIM")


if __name__ == "__main__":
    unittest.main()
