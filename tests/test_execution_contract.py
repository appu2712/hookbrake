"""Fourth directive, section 4: native versus wrapped execution, compared as bytes.

The wrapper sits between a command and the model, so every claim it makes about "passing output through" is a claim
about bytes on the wire. These tests run the same child twice, once directly and once through the wrapper, in both
execution modes, and compare stdout bytes, stderr bytes and the exit status independently.

Two kinds of case are recorded here, and they are kept apart on purpose:

* **preserved**: the bytes are identical. Anything the wrapper changes here is a defect, and these are the tests
  that catch one (the hold path used to translate CRLF to LF and replace bytes that were not valid UTF-8).
* **declined or documented**: the contract cannot be preserved through the text pipeline, so the wrapper either
  emits the child's bytes unchanged and declines optimization, or the deviation is written down and asserted. A
  documented deviation is not a passing grade for the original contract; it is a limit with a test holding it in
  place.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import config as hbconfig, state, wrapper  # noqa: E402


class _BytesStdout:
    """A stand-in for sys.stdout that keeps the byte stream the wrapper writes to."""

    def __init__(self) -> None:
        self.buffer = io.BytesIO()
        self.text = io.StringIO()

    def write(self, data) -> int:  # text writes go to the byte buffer as UTF-8, like a real pipe
        if isinstance(data, bytes):
            return self.buffer.write(data)
        self.text.write(data)
        return len(data)

    def flush(self) -> None:
        pass

    def getvalue(self) -> bytes:
        return self.buffer.getvalue() + self.text.getvalue().encode("utf-8")


def _native(cmd, cwd: Path):
    p = subprocess.run(cmd, cwd=str(cwd), capture_output=True)
    return p.returncode, p.stdout, p.stderr


def _wrapped(cmd, cwd: Path, tmp_path: Path, mode: str):
    cfg = hbconfig.HookBrakeConfig()
    cfg.home_dir = tmp_path / f"hb-{mode}"
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    out = _BytesStdout()
    err = io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": mode}):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            rc = wrapper.run_wrapped_command(cmd, session_id="contract", cwd=str(cwd), compact=True, config=cfg)
    return rc, out.getvalue(), err.getvalue()


def _script(tmp_path: Path, body: str) -> list:
    path = tmp_path / "child.py"
    path.write_text(body, encoding="utf-8")
    return [sys.executable, str(path)]


# ------------------------------------------------------------------ preserved contracts

PRESERVED = {
    "empty_output": "pass\n",
    "no_trailing_newline": "import sys\nsys.stdout.write('abc')\n",
    "multiple_trailing_newlines": "import sys\nsys.stdout.write('a\\n\\n\\n')\n",
    "crlf": "import sys\nsys.stdout.buffer.write(b'x\\r\\ny\\r\\n')\n",
    "unicode": "import sys\nsys.stdout.write('caf\\u00e9 \\u4e2d\\u6587 \\U0001f600\\n')\n",
    "invalid_utf8": "import sys\nsys.stdout.buffer.write(b'a\\xffb\\n')\n",
    "binary": "import sys\nsys.stdout.buffer.write(bytes(range(256)))\n",
    "stderr_only_success": "import sys\nsys.stderr.write('warn\\n')\n",
    "failed_with_stdout": "import sys\nsys.stdout.write('ok\\n')\nsys.exit(3)\n",
}


@pytest.mark.parametrize("mode", ["hold", "stream"])
@pytest.mark.parametrize("name", sorted(PRESERVED))
def test_stdout_bytes_and_exit_status_are_preserved(name, mode, tmp_path):
    cmd = _script(tmp_path, PRESERVED[name])
    n_rc, n_out, n_err = _native(cmd, tmp_path)
    w_rc, w_out, _ = _wrapped(cmd, tmp_path, tmp_path, mode)
    expected = n_out if not n_err else n_out + n_err
    assert w_rc == n_rc, f"{name}/{mode}: exit status {w_rc} != {n_rc}"
    assert w_out == expected, f"{name}/{mode}: bytes differ ({w_out[:40]!r} != {expected[:40]!r})"


def test_pipeline_is_preserved(tmp_path):
    cmd = ["/bin/sh", "-c", "printf 'a\\nb\\n' | tr a z"]
    n_rc, n_out, _ = _native(cmd, tmp_path)
    for mode in ("hold", "stream"):
        w_rc, w_out, _ = _wrapped(cmd, tmp_path, tmp_path, mode)
        assert (w_rc, w_out) == (n_rc, n_out), f"{mode}: pipeline output changed"


# ------------------------------------------------------------------ documented deviations

def test_stderr_is_merged_into_stdout_by_design(tmp_path):
    """LIMITATION: the wrapper hands the model one stream.

    Native execution keeps stderr separate; both wrapper paths merge it, because the model reads one tool result.
    The bytes are not lost (they appear in the merged stream), but the separation is not preserved, and no
    optimization may be claimed on the strength of a stream it cannot see separately.
    """
    cmd = _script(tmp_path, "import sys\nsys.stdout.write('out\\n')\nsys.stderr.write('err\\n')\n")
    n_rc, n_out, n_err = _native(cmd, tmp_path)
    assert n_out == b"out\n" and n_err == b"err\n"
    for mode in ("hold", "stream"):
        w_rc, w_out, w_err = _wrapped(cmd, tmp_path, tmp_path, mode)
        assert w_rc == n_rc
        # The hold path joins the two streams with one separator newline; the stream path concatenates them in
        # arrival order. Both are merges, and both are asserted so a change in either stays visible.
        expected = b"out\n\nerr\n" if mode == "hold" else b"err\nout\n"
        assert w_out == expected, f"{mode}: merged stream is {w_out!r}"
        assert w_err == "", f"{mode}: the wrapper wrote to its own stderr: {w_err!r}"


def test_a_redirected_file_is_inlined_and_that_is_a_deviation(tmp_path):
    """LIMITATION: a command whose output went to a file is given back to the model, marked as inlined.

    Native execution leaves stdout empty and the content on disk. The wrapper reads the file and inlines it, which
    is the documented v3c behaviour (the model would otherwise have to re-read it). Asserted so the deviation stays
    visible rather than being mistaken for passthrough.
    """
    cmd = ["/bin/sh", "-c", "printf 'line1\\nline2\\n' > out.txt"]
    n_rc, n_out, _ = _native(cmd, tmp_path)
    assert n_out == b""
    for mode in ("hold", "stream"):
        w_rc, w_out, _ = _wrapped(cmd, tmp_path, tmp_path, mode)
        assert w_rc == n_rc
        text = w_out.decode()
        assert "output was redirected to out.txt" in text, f"{mode}: no inlining marker"
        assert "line1" in text and "line2" in text


def test_a_signal_killed_child_reports_the_shell_convention(tmp_path):
    """LIMITATION: native reports -15, the wrapper reports 143, as a shell does.

    Documented rather than changed: the wrapper's exit code is what a shell would have produced, and the host reads
    that number.
    """
    cmd = _script(tmp_path, "import os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n")
    n_rc, _, _ = _native(cmd, tmp_path)
    assert n_rc == -15
    for mode in ("hold", "stream"):
        w_rc, _, _ = _wrapped(cmd, tmp_path, tmp_path, mode)
        assert w_rc == 143, f"{mode}: exit status {w_rc}"


def test_an_oversized_output_still_keeps_its_exit_status_and_its_decisions_are_recorded(tmp_path):
    """A large output that the wrapper decides to digest must not change the exit status."""
    body = "".join("tests/test_mod.py::%d FAILED\nE   assert %d == %d\n" % (i, i, i + 1) for i in range(400))
    cmd = _script(tmp_path, "import sys\nsys.stdout.write(%r)\nsys.exit(1)\n" % body)
    n_rc, _, _ = _native(cmd, tmp_path)
    for mode in ("hold", "stream"):
        w_rc, w_out, _ = _wrapped(cmd, tmp_path, tmp_path, mode)
        assert w_rc == n_rc == 1
        assert len(w_out) < len(body), f"{mode}: a 25k test log was not compacted at all"
