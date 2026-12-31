"""Saved-output files: planted links, stale files and unwritable storage (POSIX, non-root). Synthetic data only."""
import contextlib, hashlib, os, random, stat, sys, tempfile, unittest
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

@contextlib.contextmanager
def _fallback(directory):
    """Point the per-user artifact fallback at a temporary directory (None: no fallback at all) for one block."""
    import hookbrake.config as hbconfig
    from unittest import mock

    with mock.patch.object(hbconfig, "artifact_fallback_candidates",
                           lambda: [directory] if directory is not None else []), \
         mock.patch.object(hbconfig, "artifact_fallback_dir", lambda: directory):
        yield


def _run(kind, d):
    out = compact_output(LOG, threshold_chars=4000, artifacts_dir=d).text; return out, LOG

KINDS = ["compact"]


@unittest.skipUnless(_POSIX_NON_ROOT, "needs POSIX non-root")
class ArtifactSafety(unittest.TestCase):
    def test_planted_symlink_to_existing_file_is_not_followed(self):
        # Contract change (2026-11-29): the writer is no-clobber. Previously the
        # planted symlink was atomically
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
                self.assertEqual(victim.read_text(encoding='utf-8'), "VICTIM"); self.assertEqual(stat.S_IMODE(os.stat(victim).st_mode), 0o644)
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
        # Contract change (2026-11-29): a file already at the
        # content-derived name with DIFFERENT content (stale partial, hash-prefix collision,
        # or plant) is never overwritten; the write fails safe and the marker says the output
        # could not be saved. Same-content files are reused (see test_artifact_writer.py).
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                text = DENSE if kind == "window" else LOG
                d = tmp_path / "a"; d.mkdir(); (d / _name(text)).write_text("OLD PARTIAL")
                out, full = _run(kind, d)
                self.assertEqual((d / _name(text)).read_text(encoding='utf-8'), "OLD PARTIAL")
                self.assertIn("could not be saved", out)

    def test_unwritable_dir_does_not_raise_and_saves_to_the_per_user_fallback(self):
        # Contract change (2026-12-31): an artifacts directory that cannot take a file is a host limit, not the end of
        # the output. The writer falls back to a per-user location outside any working tree, so the printed pointer
        # still opens; nothing is written into the configured directory, and the pointer never names it.
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                d = tmp_path / "ro"; d.mkdir(); os.chmod(d, 0o500)
                alt = tmp_path / "fallback"
                try:
                    with _fallback(alt):
                        out, full = _run(kind, d)
                finally:
                    os.chmod(d, 0o700)
                self.assertFalse(any(p for p in d.iterdir()))
                if kind == "window":
                    self.assertIsNone(out)  # caller falls back to ordinary compaction
                else:
                    self.assertNotIn(str(d), out)
                    self.assertNotIn("could not be saved", out)
                    self.assertTrue(list(alt.glob("*.log")), "the fallback must hold the saved output")

    def test_when_no_fallback_exists_the_output_says_where_it_would_have_gone(self):
        # The honest failure: no handle, and the directory named, so the user can re-run outside the sandbox.
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                d = tmp_path / "ro"; d.mkdir(); os.chmod(d, 0o500)
                try:
                    with _fallback(None):
                        out, full = _run(kind, d)
                finally:
                    os.chmod(d, 0o700)
                if kind == "window":
                    self.assertIsNone(out)
                else:
                    self.assertIn("full output could not be saved", out)
                    self.assertIn(f"it would go to {d}", out)

    def test_artifacts_path_is_a_file(self):
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                d = tmp_path / "f"; d.write_text("x")
                alt = tmp_path / "saved-elsewhere"   # not a name that shares a prefix with d
                with _fallback(alt):
                    out, full = _run(kind, d)
                self.assertTrue(out is None or (f"raw log: {d}" not in out and "sed -n" not in out))
                if out is not None:
                    self.assertTrue(list(alt.glob("*.log")), "the output must still be saved somewhere")

    def test_artifacts_dir_symlink_is_refused(self):
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                tmp_path = Path(td)
                real = tmp_path / "real"; real.mkdir(); d = tmp_path / "link"; os.symlink(real, d)
                alt = tmp_path / "fallback"
                with _fallback(alt):
                    out, full = _run(kind, d)
                self.assertEqual(list(real.iterdir()), [])
                # A planted symlink is a refusal, not an unusable location: no fallback is used for it.
                self.assertFalse(alt.exists() and any(alt.iterdir()), "a refused directory must not be routed around")
                self.assertTrue(out is None or ("raw log:" not in out and "sed -n" not in out))


if __name__ == "__main__":
    unittest.main()
