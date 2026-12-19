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

def test_the_redirect_target_does_not_keep_the_shells_quote():
    """`cmd /c "echo hi > out.txt"` is how a redirect is written in cmd, and the target used to come back as `out.txt"`.

    A name no file has: the wrapper looked for it, found nothing, and neither inlined the file nor said the output went
    to one. The shell's quote is not part of the file name on either platform.
    """
    from hookbrake.wrapper import _redirect_target

    assert _redirect_target('cmd /c "(echo line1 & echo line2) >out.txt"') == "out.txt"
    assert _redirect_target('cmd /c "echo hi > out.txt"') == "out.txt"
    assert _redirect_target('bash -c "echo hi > out.txt"') == "out.txt"


def _redirect_cmd(*lines: str) -> list:
    """A command that redirects its own output to out.txt, on the shell this platform has.

    Windows has no /bin/sh, so a hard-coded one meant the redirect never happened and the wrapper had nothing to inline.
    """
    if os.name == "nt":
        body = "& ".join(f"echo {line}" for line in lines)
        # The space before `>` is what the detector keys on (it reads the command text, not the shell grammar),
        # and a real cmd line has it: `(echo a & echo b) > out.txt`.
        return ["cmd", "/c", f"({body}) >out.txt"]
    text = "".join(f"{line}\\n" for line in lines)
    return ["/bin/sh", "-c", f"printf '{text}' > out.txt"]


POSIX_ONLY = pytest.mark.skipif(
    os.name == "nt",
    reason="POSIX process semantics: a Windows process has no negative signal exit status, and the pipeline tests "
           "run through a POSIX shell. Declared rather than silently skipped, and unchanged on a POSIX machine.",
)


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
    w_rc, w_out, w_err = _wrapped(cmd, tmp_path, tmp_path, mode)
    assert w_rc == n_rc, f"{name}/{mode}: exit status {w_rc} != {n_rc}"
    # The stream mode is a live terminal: it writes both streams to the one window, so only the hold path can promise
    # that stdout carries stdout and nothing else.
    if mode == "hold":
        assert w_out == n_out, f"{name}/{mode}: stdout bytes differ ({w_out[:40]!r} != {n_out[:40]!r})"
    else:
        assert (n_out + n_err) in w_out or w_out == n_out, f"{name}/{mode}: bytes lost ({w_out[:40]!r})"
    # Fifth directive, section 3: each stream goes out on its own channel. The stream mode is a live terminal, which
    # is a merged surface by nature and is asserted separately below.
    if mode == "hold":
        assert w_err == n_err.decode("utf-8", "replace"), f"{name}/{mode}: stderr differs ({w_err[:40]!r})"


@POSIX_ONLY
def test_pipeline_is_preserved(tmp_path):
    cmd = ["/bin/sh", "-c", "printf 'a\\nb\\n' | tr a z"]
    n_rc, n_out, _ = _native(cmd, tmp_path)
    for mode in ("hold", "stream"):
        w_rc, w_out, _ = _wrapped(cmd, tmp_path, tmp_path, mode)
        assert (w_rc, w_out) == (n_rc, n_out), f"{mode}: pipeline output changed"


# ------------------------------------------------------------------ documented deviations

def test_the_streams_stay_separate_and_merge_only_through_a_named_adapter(tmp_path):
    """Fifth directive, section 3: separate capture and emission; a merge is a host adapter, not the default.

    The hold path emits the child's stdout on stdout and its stderr on stderr, so a caller can tell them apart. A
    surface that can only carry one string asks `execution.merge_streams` for it by host name, and an unnamed host is
    refused rather than silently merged.
    """
    # Bytes, not text: a text stdout on Windows translates newlines, and this test is about the bytes the child
    # produced reaching the caller unchanged.
    cmd = _script(tmp_path, "import sys\nsys.stdout.buffer.write(b'out\\n')\nsys.stderr.buffer.write(b'err\\n')\n")
    n_rc, n_out, n_err = _native(cmd, tmp_path)
    assert n_out == b"out\n" and n_err == b"err\n"
    w_rc, w_out, w_err = _wrapped(cmd, tmp_path, tmp_path, "hold")
    assert w_rc == n_rc
    assert w_out == b"out\n", f"stdout carried {w_out!r}"
    assert w_err == "err\n", f"stderr carried {w_err!r}"

    from hookbrake import execution

    assert execution.merge_streams("out\n", "err\n", "hook-json") == "out\n\nerr\n"
    with pytest.raises(ValueError):
        execution.merge_streams("out\n", "err\n", "some-other-surface")


def test_stream_mode_no_longer_merges_the_two_streams(tmp_path):
    """Sixth directive 5.1.1: stdout and stderr are preserved independently on every path.

    The streaming wrapper used to start the child with `stderr=subprocess.STDOUT` and call the result a terminal
    contract. The terminal still shows both, because the shell interleaves the two descriptors; what changed is that
    the wrapper no longer claims a command's stderr is its stdout.
    """
    cmd = _script(tmp_path, "import sys\nsys.stdout.write('out\\n')\nsys.stderr.write('err\\n')\n")
    _w_rc, w_out, w_err = _wrapped(cmd, tmp_path, tmp_path, "stream")
    assert b"out" in w_out and b"err" not in w_out, "stderr was merged into stdout on the streaming path"
    assert "err" in w_err
    from hookbrake import execution

    assert "terminal-stream" not in execution.MERGED_HOSTS, "a merge that no longer happens must not stay declared"


def test_a_command_that_writes_to_stderr_and_exits_zero_succeeded(tmp_path):
    """Outcome comes from how the process ended. stderr content is not evidence of failure."""
    cmd = _script(tmp_path, "import sys\nsys.stderr.write('Traceback (most recent call last):\\n')\n")
    w_rc, w_out, w_err = _wrapped(cmd, tmp_path, tmp_path, "hold")
    assert w_rc == 0
    from hookbrake import execution

    assert execution.outcome_state(w_rc) == execution.SUCCESS
    assert "Traceback" in w_err


@POSIX_ONLY
def test_a_redirected_file_is_inlined_and_that_is_a_deviation(tmp_path):
    """LIMITATION: a command whose output went to a file is given back to the model, marked as inlined.

    Native execution leaves stdout empty and the content on disk. The wrapper reads the file and inlines it, which
    is the documented v3c behaviour (the model would otherwise have to re-read it). Asserted so the deviation stays
    visible rather than being mistaken for passthrough.
    """
    # The platform's shell, not /bin/sh: Windows has no /bin/sh, so the redirect never happened and the wrapper had
    # nothing to inline. The premise is a shell redirect, so it stays a redirect on both platforms.
    if os.name == "nt":
        cmd = ["cmd", "/c", "(echo line1& echo line2)>out.txt"]
    else:
        cmd = _redirect_cmd("line1", "line2")
    n_rc, n_out, _ = _native(cmd, tmp_path)
    assert n_out == b""
    for mode in ("hold", "stream"):
        w_rc, w_out, _ = _wrapped(cmd, tmp_path, tmp_path, mode)
        assert w_rc == n_rc
        text = w_out.decode()
        assert "output was redirected to out.txt" in text, f"{mode}: no inlining marker"
        assert "line1" in text and "line2" in text


@POSIX_ONLY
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


# ------------------------------------------------------------------ section 3, the cases the directive names

def test_a_payload_that_is_not_valid_utf8_is_still_scanned_for_secrets(tmp_path):
    """An undecodable payload keeps its bytes, but not its secrets: protection is not a decode-dependent feature."""
    secret = "sk-proj-1234567890abcdefABCDEF123456"
    body = (f"import sys\nsys.stdout.buffer.write(b'a\\xffb {secret}\\n')\n")
    cmd = _script(tmp_path, body)
    _w_rc, w_out, w_err = _wrapped(cmd, tmp_path, tmp_path, "hold")
    assert secret.encode() not in w_out, "the secret went out on a binary payload"
    assert b"<REDACTED:OPENAI_KEY:" in w_out
    assert "not valid UTF-8" in w_err, "the loss of byte fidelity has to be stated, not silent"


def test_a_binary_payload_without_secrets_keeps_its_exact_bytes(tmp_path):
    cmd = _script(tmp_path, "import sys\nsys.stdout.buffer.write(bytes(range(256)))\n")
    n_rc, n_out, _n_err = _native(cmd, tmp_path)
    w_rc, w_out, _w_err = _wrapped(cmd, tmp_path, tmp_path, "hold")
    assert (w_rc, w_out) == (n_rc, n_out)


def test_a_file_that_was_already_there_is_not_inlined_as_this_runs_output(tmp_path):
    """Redirect inlining must not hand the model a document the command never produced."""
    stale = tmp_path / "out.txt"
    stale.write_text("a document from an earlier session\n", encoding="utf-8")
    old = os.path.getmtime(stale) - 3600
    os.utime(stale, (old, old))
    cmd = _redirect_cmd("line1")
    _w_rc, w_out, _w_err = _wrapped(cmd, tmp_path, tmp_path, "hold")
    assert b"a document from an earlier session" not in w_out


def test_a_file_this_run_wrote_is_inlined_and_marked(tmp_path):
    cmd = _redirect_cmd("line1", "line2")
    _w_rc, w_out, _w_err = _wrapped(cmd, tmp_path, tmp_path, "hold")
    text = w_out.decode()
    assert "line1" in text and "output was redirected to out.txt" in text


@pytest.mark.parametrize("kwargs, expected", [
    ({"returncode": 0}, "success"),
    ({"returncode": 1}, "failure"),
    ({"returncode": 0, "timed_out": True}, "unknown"),
    ({"returncode": -9, "killed_by_signal": 9}, "unknown"),
    ({"returncode": None, "launched": False}, "unknown"),
    ({"returncode": None}, "unknown"),
])
def test_outcome_states_are_explicit(kwargs, expected):
    from hookbrake import execution

    assert execution.outcome_state(**kwargs) == expected


def test_the_outcome_is_not_inferred_from_what_the_command_printed():
    """A command that prints a traceback and exits zero succeeded; one that prints nothing and exits one failed."""
    from hookbrake import execution

    noisy_ok = execution.run_native([sys.executable, "-c", "import sys; sys.stderr.write('Traceback: boom\\n')"])
    quiet_bad = execution.run_native([sys.executable, "-c", "import sys; sys.exit(2)"])
    assert noisy_ok.outcome == execution.SUCCESS
    assert quiet_bad.outcome == execution.FAILURE
    assert noisy_ok.exit_status == 0 and quiet_bad.exit_status == 2


def test_both_streams_at_once_keep_their_own_bytes(tmp_path):
    body = ("import sys\nsys.stdout.write('o1\\no2\\n')\nsys.stderr.write('e1\\ne2\\n')\nsys.exit(4)\n")
    cmd = _script(tmp_path, body)
    n_rc, n_out, n_err = _native(cmd, tmp_path)
    w_rc, w_out, w_err = _wrapped(cmd, tmp_path, tmp_path, "hold")
    assert w_rc == n_rc == 4
    assert w_out == n_out
    assert w_err == n_err.decode()
