"""The child's bytes leave the wrapper as bytes, on every path that carries them.

`sys.stdout` and `sys.stderr` are text streams, and on Windows a text stream turns every "\\n" into "\\r\\n" on write.
A test that runs on Linux cannot see that: the POSIX text stream never translates. So these tests replace the two
streams with ones that behave the way Windows does - `write()` translates, `.buffer.write()` does not - and then
assert the child's own bytes, not a platform's idea of them.

Every child here writes bytes (`sys.stdout.buffer`), never text: a child writing text translates its own newlines on
Windows before the wrapper sees anything, and the test would then be measuring the child's platform.

The tests that carry the child's output fail if a payload path emits through `execution.emit_text`.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest import mock

import pytest

from hookbrake.config import HookBrakeConfig
from hookbrake.wrapper import run_wrapped_command

AWS_EXAMPLE = "AKIAIOSFODNN7EXAMPLE"


class _Buffer:
    """The binary buffer behind a text stream: bytes go out as they arrive."""

    def __init__(self, stream: "_WindowsStream") -> None:
        self._stream = stream

    def write(self, data: bytes) -> int:
        self._stream.emitted += bytes(data)
        return len(data)

    def flush(self) -> None:
        return None


class _WindowsStream:
    """A text stream that translates newlines the way a Windows console stream does."""

    def __init__(self) -> None:
        self.emitted = bytearray()
        self.text_writes = 0

    def write(self, text: str) -> int:
        self.text_writes += 1
        self.emitted += text.replace("\n", "\r\n").encode("utf-8")
        return len(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False

    @property
    def encoding(self) -> str:
        return "utf-8"

    @property
    def buffer(self) -> _Buffer:
        return _Buffer(self)


def _run(tmp_path: Path, child: list, mode: str | None):
    home = tmp_path / "hb"
    home.mkdir(parents=True, exist_ok=True)
    cfg = HookBrakeConfig(home_dir=home)
    cfg.redact_secrets = True
    out, err = _WindowsStream(), _WindowsStream()
    env = {"HOOKBRAKE_WRAP_MODE": mode} if mode else {}
    with mock.patch.dict(os.environ, env):
        if mode is None:
            os.environ.pop("HOOKBRAKE_WRAP_MODE", None)
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = run_wrapped_command(child, cwd=str(tmp_path), config=cfg)
    return code, bytes(out.emitted), bytes(err.emitted)


def test_stream_mode_keeps_the_childs_stderr_bytes(tmp_path):
    """The stream mode drains stderr on its own thread; that path must write bytes, not text."""
    # The child writes bytes, not text: on Windows its own text stream would turn "\\n" into "\\r\\n" before the
    # wrapper ever saw it, and the test would then be measuring the child's platform rather than the wrapper's.
    child = [sys.executable, "-c",
             "import sys; sys.stderr.buffer.write(b'first line\\nsecond line\\n'); sys.stderr.flush()"]
    code, _out, err = _run(tmp_path, child, "stream")

    assert code == 0
    assert b"first line\nsecond line\n" in err, err
    assert b"first line\r\n" not in err, f"a text stream rewrote the child's newlines: {err!r}"


def test_a_redacted_undecodable_payload_keeps_its_bytes(tmp_path):
    """Output that is not valid UTF-8 is shown lossily when a secret is in it; that payload is still bytes."""
    script = ("import sys; sys.stdout.buffer.write(b'bad \\xff\\xfe bytes\\n"
              f"token {AWS_EXAMPLE}\\n"
              "'); sys.stdout.flush()")
    child = [sys.executable, "-c", script]
    code, out, _err = _run(tmp_path, child, None)

    assert code == 0
    assert AWS_EXAMPLE.encode() not in out, "the secret must not survive"
    assert b"bytes\r\n" not in out, f"a text stream rewrote the payload's newlines: {out!r}"


@pytest.mark.parametrize("mode", [None, "stream"])
def test_a_plain_stdout_payload_keeps_its_bytes(tmp_path, mode):
    """The path that was already byte-exact stays that way in both modes."""
    child = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'alpha\\nbeta\\n'); sys.stdout.flush()"]
    code, out, _err = _run(tmp_path, child, mode)

    assert code == 0
    assert b"alpha\nbeta\n" in out, out
    assert b"alpha\r\nbeta" not in out, f"a text stream rewrote the payload's newlines: {out!r}"
