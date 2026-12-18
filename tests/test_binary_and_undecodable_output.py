"""Directive 01.5: output the compactor cannot decode is never optimised, and the security behaviour still holds.

Three claims, all tested through the real wrapper:

* exact passthrough. Invalid UTF-8 is emitted byte for byte, with the child's exit code and no marker added.
* redaction still applies. A secret in the decodable part of an undecodable stream is scrubbed, and the notice says the
  payload is shown lossily because the original bytes cannot be protected.
* determinism. The same capture produces the same bytes from two fresh sessions.

The AWS key is the documentation example, not a live credential.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY_EXE = sys.executable
AWS_EXAMPLE = "AKIAIOSFODNN7EXAMPLE"


def _run_wrapped(tmp_path: Path, name: str, script: str) -> subprocess.CompletedProcess:
    home = tmp_path / name
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text("compact_threshold_chars = 500\ndigest_min_chars = 0\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOOKBRAKE_HOME": str(home)}
    # A Python child, not `bash -c`: on Windows `bash` is WSL, which the runner does not have, so the test measured
    # WSL's error rather than the wrapper's handling of undecodable bytes.
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", PY_EXE, "-c", script],
                          env=env, capture_output=True, timeout=120)


def test_binary_output_passes_through_byte_identical(tmp_path):
    raw = b"\xff\xfe hello \x80 world\n"
    out = _run_wrapped(tmp_path, "bin",
                       "import sys;sys.stdout.buffer.write(b'\\xff\\xfe hello \\x80 world\\n');sys.exit(7)")
    assert out.returncode == 7, "the child's exit code is the wrapper's exit code"
    assert out.stdout == raw, "an undecodable payload must be emitted byte for byte"
    assert b"hookbrake" not in out.stdout.lower(), "no marker may be added to a payload that was not optimised"


def test_a_secret_in_an_undecodable_stream_is_still_redacted_and_says_why(tmp_path):
    out = _run_wrapped(tmp_path, "secret",
                       f"import sys;sys.stdout.buffer.write(b'{AWS_EXAMPLE} \\xff trailing\\n')")
    assert out.returncode == 0
    text = out.stdout.decode("utf-8", "replace")
    assert AWS_EXAMPLE not in text, "redaction is not optional because the payload was undecodable"
    assert "<REDACTED:" in text
    assert "not valid UTF-8" in out.stderr.decode("utf-8", "replace"), (
        "the notice must say the payload is lossy, so a reader is not misled about the bytes")


def test_the_same_capture_produces_identical_bytes_from_two_fresh_sessions(tmp_path):
    script = "import sys;sys.stdout.buffer.write(b'line one\\nline two\\n\\xff\\n')"
    first = _run_wrapped(tmp_path, "det-a", script)
    second = _run_wrapped(tmp_path, "det-b", script)
    assert first.returncode == second.returncode == 0
    assert hashlib.sha256(first.stdout).hexdigest() == hashlib.sha256(second.stdout).hexdigest(), (
        "emission must be deterministic for the same capture, which is what makes a hash check meaningful")


def test_a_windows_console_stream_is_text_not_binary():
    """A Windows console command writes UTF-16LE. Reading it as 'not utf-8' handed the model NUL-separated mojibake."""
    from hookbrake.execution import decode_streams

    with_bom = "Windows Subsystem for Linux\n".encode("utf-16-le")
    streams = decode_streams(with_bom, b"")
    assert streams.binary is False
    assert "Windows Subsystem for Linux" in streams.stdout_text

    no_bom = "error: 2 files\n".encode("utf-16-le")
    streams = decode_streams(no_bom, b"")
    assert streams.binary is False and "error: 2 files" in streams.stdout_text


def test_a_bom_alone_does_not_make_a_binary_payload_text():
    """The passthrough contract wins: a payload that merely starts with a BOM is still undecodable, and is not rewritten."""
    from hookbrake.execution import decode_streams

    raw = b"\xff\xfe hello \x80 world\n"
    streams = decode_streams(raw, b"")
    assert streams.binary is True
    assert streams.raw_stdout == raw
