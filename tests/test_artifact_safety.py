"""Saved-output files: planted links, stale files and unwritable storage (POSIX, non-root). Synthetic data only."""
import hashlib, os, random, stat, sys, tempfile, unittest
from pathlib import Path
from hookbrake.compactor import compact_output

_POSIX_NON_ROOT = os.name == "posix" and not (hasattr(os, "geteuid") and os.geteuid() == 0)


def _dense():
    r = random.Random(5); w = "alpha beta gamma delta omega sigma kappa theta zeta iota lambda rho tau phi chi psi".split()
    return "\n".join(" ".join(r.choice(w) for _ in range(7)) + f" {i}" for i in range(900))

DENSE = _dense()
LOG = "\n".join(f"INFO {i} same shape ok" for i in range(3000))

def _name(text):
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:12] + ".log"

def _run(kind, d):
    out = compact_output(LOG, threshold_chars=4000, artifacts_dir=d).text; return out, LOG

KINDS = ["compact"]


@unittest.skipUnless(_POSIX_NON_ROOT, "needs POSIX non-root")
class ArtifactSafety(unittest.TestCase):
    def test_planted_symlink_to_existing_file_is_not_followed(self):
        # Contract CHANGE (2026-11-29, per independent review of the artifact-retrieval
        # patch): the writer is no-clobber. Previously the planted symlink was atomically
        # REPLACED by the fresh 0600 file. Now nothing is written through or over a planted
        # link: the victim and the link stay exactly as they are, and the compacted output
        # honestly advertises "full output could not be saved".
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                text = DENSE if kind == "window" else LOG
                d = tmp_path / "a"; d.mkdir(); victim = tmp_path / "victim.txt"; victim.write_text("VICTIM"); os.chmod(victim, 0o644)
                os.symlink(victim, d / _name(text))
                out, full = _run(kind, d)
                self.assertEqual(victim.read_text(), "VICTIM"); self.assertEqual(stat.S_IMODE(os.stat(victim).st_mode), 0o644)
                f = d / _name(text)
                self.assertTrue(f.is_symlink(), "planted symlink must be left in place, not replaced")
                self.assertIn("could not be saved", out)

    def test_dangling_symlink_creates_nothing_outside(self):
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                text = DENSE if kind == "window" else LOG
                d = tmp_path / "a"; d.mkdir(); target = tmp_path / "new_target.txt"
                os.symlink(target, d / _name(text)); _run(kind, d)
                self.assertFalse(target.exists())

    def test_stale_same_name_file_is_not_clobbered(self):
        # Contract CHANGE (2026-11-29, per independent review): a file already at the
        # content-derived name with DIFFERENT content (stale partial, hash-prefix collision,
        # or plant) is never overwritten; the write fails safe and the marker says the output
        # could not be saved. Same-content files are reused (see test_artifact_writer.py).
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                text = DENSE if kind == "window" else LOG
                d = tmp_path / "a"; d.mkdir(); (d / _name(text)).write_text("OLD PARTIAL")
                out, full = _run(kind, d)
                self.assertEqual((d / _name(text)).read_text(), "OLD PARTIAL")
                self.assertIn("could not be saved", out)

    def test_unwritable_dir_does_not_raise_and_advertises_no_file(self):
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                d = tmp_path / "ro"; d.mkdir(); os.chmod(d, 0o500)
                try:
                    out, full = _run(kind, d)
                finally:
                    os.chmod(d, 0o700)
                self.assertFalse(any(p for p in d.iterdir()))
                if kind == "window":
                    self.assertIsNone(out)  # caller falls back to ordinary compaction
                else:
                    self.assertNotIn("raw log:", out); self.assertNotIn("sed -n", out); self.assertIn("could not be saved", out)

    def test_artifacts_path_is_a_file(self):
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                d = tmp_path / "f"; d.write_text("x")
                out, full = _run(kind, d)
                self.assertTrue(out is None or ("raw log:" not in out and "sed -n" not in out))

    def test_artifacts_dir_symlink_is_refused(self):
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                real = tmp_path / "real"; real.mkdir(); d = tmp_path / "link"; os.symlink(real, d)
                out, full = _run(kind, d)
                self.assertEqual(list(real.iterdir()), [])
                self.assertTrue(out is None or ("raw log:" not in out and "sed -n" not in out))


if __name__ == "__main__":
    unittest.main()
