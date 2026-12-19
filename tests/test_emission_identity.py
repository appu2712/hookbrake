"""Directive 01.4: what is emitted is the selected candidate, not the candidate plus a late edit.

Three properties, all observable through the real wrapper:

* a mandatory notice appears exactly once, and never inside the payload it describes;
* the payload ends with its recovery pointer, so nothing was appended after selection;
* the same capture from two fresh sessions emits identical bytes, which is what makes an identity check meaningful.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt"
PY_EXE = sys.executable
AWS_EXAMPLE = "AKIAIOSFODNN7EXAMPLE"


def _wrap(tmp_path: Path, name: str, target: Path) -> subprocess.CompletedProcess:
    home = tmp_path / name
    (home / "art").mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        # A single-quoted TOML literal, so a Windows path needs no escaping and the file parses on any platform.
        "compact_threshold_chars = 500\ndigest_min_chars = 0\nartifacts_dir = '" + str(home / "art") + "'\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOOKBRAKE_HOME": str(home)}
    # A Python child, not `bash -c "cat ..."`: on Windows `bash` resolves to WSL, which the runner does not have, so
    # every one of these tests measured WSL's error message instead of the payload. The child writes bytes, which is
    # what byte-exactness is about.
    child = [PY_EXE, "-c", "import sys;sys.stdout.buffer.write(open(sys.argv[1],'rb').read())", str(target)]
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", *child],
                          env=env, capture_output=True, text=True, timeout=120)


def _capture(tmp_path: Path) -> Path:
    target = tmp_path / "with-secret.log"
    target.write_text(FIXTURE.read_text(encoding='utf-8') + f"token {AWS_EXAMPLE}\n", encoding="utf-8")
    return target


def test_a_mandatory_notice_appears_once_and_outside_the_payload(tmp_path):
    out = _wrap(tmp_path, "once", _capture(tmp_path))
    assert out.returncode == 0, out.stderr
    combined = out.stdout + out.stderr
    assert combined.count("Redacted 1 secret") == 1, "a mandatory notice must be represented exactly once"
    assert "Redacted" not in out.stdout, "the notice belongs beside the payload, not inside it"
    assert AWS_EXAMPLE not in out.stdout, "the secret must not survive in the emitted payload"


def test_the_payload_ends_with_its_recovery_pointer(tmp_path):
    out = _wrap(tmp_path, "pointer", _capture(tmp_path))
    lines = [line for line in out.stdout.splitlines() if line.strip()]
    assert lines, out.stderr
    assert lines[-1].startswith("[hookbrake: compacted"), (
        "the pointer is the last thing in the payload; anything appended after it would be a post-selection edit")
    assert lines[-1].rstrip().endswith("]"), "the pointer line must be complete, not truncated by a later append"
    assert out.stdout.count("[hookbrake: compacted") == 1, "the pointer must appear once"


def test_the_same_capture_emits_identical_bytes_from_two_fresh_sessions(tmp_path):
    capture = _capture(tmp_path)
    first = _wrap(tmp_path, "id-a", capture)
    second = _wrap(tmp_path, "id-b", capture)
    assert first.returncode == second.returncode == 0
    assert hashlib.sha256(first.stdout.encode()).hexdigest() == hashlib.sha256(second.stdout.encode()).hexdigest(), (
        "emission identity: the same capture must produce the same payload, byte for byte")
