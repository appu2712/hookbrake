"""Saved-output files: planted links, stale files and unwritable storage (POSIX, non-root). Synthetic data only."""
import hashlib, os, random, stat, sys
from pathlib import Path
import pytest
from hookbrake.compactor import compact_output

pytestmark = pytest.mark.skipif(os.name != "posix" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs POSIX non-root")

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

@pytest.mark.parametrize("kind", KINDS)
def test_planted_symlink_to_existing_file_is_not_followed(tmp_path, kind):
    text = DENSE if kind == "window" else LOG
    d = tmp_path / "a"; d.mkdir(); victim = tmp_path / "victim.txt"; victim.write_text("VICTIM"); os.chmod(victim, 0o644)
    os.symlink(victim, d / _name(text))
    out, full = _run(kind, d)
    assert victim.read_text() == "VICTIM" and stat.S_IMODE(os.stat(victim).st_mode) == 0o644
    f = d / _name(text)
    assert not f.is_symlink() and f.read_text() == full and stat.S_IMODE(os.stat(f).st_mode) == 0o600

@pytest.mark.parametrize("kind", KINDS)
def test_dangling_symlink_creates_nothing_outside(tmp_path, kind):
    text = DENSE if kind == "window" else LOG
    d = tmp_path / "a"; d.mkdir(); target = tmp_path / "new_target.txt"
    os.symlink(target, d / _name(text)); _run(kind, d)
    assert not target.exists()

@pytest.mark.parametrize("kind", KINDS)
def test_stale_same_name_file_is_replaced(tmp_path, kind):
    text = DENSE if kind == "window" else LOG
    d = tmp_path / "a"; d.mkdir(); (d / _name(text)).write_text("OLD PARTIAL")
    out, full = _run(kind, d)
    assert (d / _name(text)).read_text() == full

@pytest.mark.parametrize("kind", KINDS)
def test_unwritable_dir_does_not_raise_and_advertises_no_file(tmp_path, kind):
    d = tmp_path / "ro"; d.mkdir(); os.chmod(d, 0o500)
    try:
        out, full = _run(kind, d)
    finally:
        os.chmod(d, 0o700)
    assert not any(p for p in d.iterdir())
    if kind == "window":
        assert out is None  # caller falls back to ordinary compaction
    else:
        assert "raw log:" not in out and "sed -n" not in out and "could not be saved" in out

@pytest.mark.parametrize("kind", KINDS)
def test_artifacts_path_is_a_file(tmp_path, kind):
    d = tmp_path / "f"; d.write_text("x")
    out, full = _run(kind, d)
    assert out is None or ("raw log:" not in out and "sed -n" not in out)

@pytest.mark.parametrize("kind", KINDS)
def test_artifacts_dir_symlink_is_refused(tmp_path, kind):
    real = tmp_path / "real"; real.mkdir(); d = tmp_path / "link"; os.symlink(real, d)
    out, full = _run(kind, d)
    assert list(real.iterdir()) == []
    assert out is None or ("raw log:" not in out and "sed -n" not in out)

