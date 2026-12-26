"""HB-05: the wrapper against the same command without it, case by case.

A wrapper that changes what a command does is worse than no wrapper: the agent reasons about output it did
not get, and a failure that the shell would have reported is lost. These are differential tests - the same
command run directly and through `hookbrake wrap --`, comparing stdout, stderr and exit status.

Two differences are deliberate and are asserted here so that changing them is a decision rather than an
accident:

  * a child killed by a signal. Python reports -15 for SIGTERM; the wrapper reports 143, the shell's
    128+signal convention, because the wrapper is what a shell sees.
  * a command that cannot be launched. The exit status matches (126/127), and the message is the wrapper's
    own one line instead of a Python OSError repr.

Everything else in the table is byte-identical, including quoting, pipes, redirects, stdin, environment
expansion, the working directory and non-UTF-8 output.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parent.parent / "src")


class Result:
    def __init__(self, returncode: int, stdout: str, stderr: str):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _run(cmd, *, home: Path, cwd: Path, stdin=None, binary: bool = False) -> Result:
    env = dict(os.environ, PYTHONPATH=SRC, HOOKBRAKE_HOME=str(home), MYVAR="value with spaces")
    try:
        if binary:
            data = stdin if isinstance(stdin, bytes) else (stdin or "").encode()
            r = subprocess.run(cmd, input=data, capture_output=True, env=env, cwd=str(cwd), timeout=180)
            return Result(r.returncode, repr(r.stdout), repr(r.stderr))
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, env=env, cwd=str(cwd), timeout=180)
        return Result(r.returncode, r.stdout, r.stderr)
    except OSError as exc:
        return Result(126 if isinstance(exc, PermissionError) else 127, "", str(exc))


def _wrapped(cmd, **kw) -> Result:
    return _run([sys.executable, "-c", "import sys; from hookbrake.cli import main; sys.exit(main())",
                 "wrap", "--"] + list(cmd), **kw)


@pytest.fixture()
def env(tmp_path):
    home = tmp_path / "hb"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    return home, work


CASES = [
    ("exit-0", ["sh", "-c", "echo ok"], None),
    ("exit-1", ["sh", "-c", "echo bad >&2; exit 1"], None),
    ("exit-42", ["sh", "-c", "exit 42"], None),
    ("quoting-double", ["sh", "-c", 'echo "a b" "c\td"'], None),
    ("quoting-single", ["sh", "-c", "echo 'it'\\''s here'"], None),
    ("quoting-dollar", ["sh", "-c", 'echo "$HOME" | wc -c'], None),
    ("pipe", ["sh", "-c", 'printf "b\\na\\nc\\n" | sort | head -1'], None),
    ("redirect", ["sh", "-c", "echo hi > out.txt; cat out.txt; rm -f out.txt"], None),
    ("env", ["sh", "-c", "echo $MYVAR"], None),
    ("cwd", ["sh", "-c", "pwd"], None),
    ("stderr-only", ["sh", "-c", "echo warn >&2"], None),
    ("no-trailing-newline", ["sh", "-c", "printf 'no newline'"], None),
    ("empty-output", ["sh", "-c", "true"], None),
]


@pytest.mark.parametrize("name,cmd,stdin", CASES, ids=[c[0] for c in CASES])
def test_the_wrapper_is_transparent(env, name, cmd, stdin):
    home, work = env
    direct = _run(cmd, home=home, cwd=work, stdin=stdin)
    wrapped = _wrapped(cmd, home=home, cwd=work, stdin=stdin)
    assert wrapped.returncode == direct.returncode, f"{name}: exit status changed"
    assert wrapped.stdout == direct.stdout, f"{name}: stdout changed"
    assert wrapped.stderr == direct.stderr, f"{name}: stderr changed"


def test_non_utf8_output_passes_through_byte_for_byte(env):
    home, work = env
    cmd = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes([0xff,0xfe,0x00,0x41]))"]
    direct = _run(cmd, home=home, cwd=work, binary=True)
    wrapped = _wrapped(cmd, home=home, cwd=work, binary=True)
    assert wrapped.returncode == direct.returncode
    assert wrapped.stdout == direct.stdout, "the wrapper changed output that is not valid UTF-8"


def test_stdin_is_passed_through_byte_for_byte(env):
    """The child's stdin is the child's: the same bytes go in and come out.

    Compared in binary, not text. A text-mode pipe translates line endings on both sides, and on Windows that
    translation is what the comparison would be measuring, not the wrapper (the first Windows run of this file
    saw an extra newline for exactly that reason). Byte-level transparency is the property, so the test reads
    bytes on both sides.
    """
    home, work = env
    payload = b"piped input\nsecond line\n"
    cmd = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"]
    direct = _run(cmd, home=home, cwd=work, stdin=payload, binary=True)
    wrapped = _wrapped(cmd, home=home, cwd=work, stdin=payload, binary=True)
    assert wrapped.returncode == direct.returncode, "stdin: exit status changed"
    assert wrapped.stdout == direct.stdout, "stdin: the bytes the command read back changed"


def test_a_signal_is_reported_in_the_shells_convention(env):
    """Named difference: Python says -15, a shell says 143, and the wrapper is what the shell sees."""
    home, work = env
    cmd = [sys.executable, "-c", "import os,signal; os.kill(os.getpid(), signal.SIGTERM)"]
    direct = _run(cmd, home=home, cwd=work)
    wrapped = _wrapped(cmd, home=home, cwd=work)
    if os.name == "nt":
        # Windows has no signal exit status. The process ends with an exit code, Python reports it as a positive
        # number (15), and there is no 128 + signal convention for the wrapper to translate into. The property
        # that still holds, and the one this test asserts there, is transparency: the same number on both sides.
        assert direct.returncode == 15, direct.returncode
        assert wrapped.returncode == direct.returncode, "the wrapper changed a Windows exit code"
        assert wrapped.stdout == direct.stdout and wrapped.stderr == direct.stderr
        return
    assert direct.returncode == -15
    assert wrapped.returncode == 143
    assert wrapped.stdout == direct.stdout and wrapped.stderr == direct.stderr


def test_sigint_is_reported_as_130(env):
    home, work = env
    cmd = [sys.executable, "-c", "import os,signal; os.kill(os.getpid(), signal.SIGINT)"]
    wrapped = _wrapped(cmd, home=home, cwd=work).returncode
    if os.name == "nt":
        # Windows delivers a console interrupt rather than raising a signal in the child, so the status is the
        # interpreter's own (2), not 130. There is no 128 + signal form to report, and the doc says so.
        assert wrapped == 2, wrapped
        return
    assert wrapped == 130


def test_a_command_that_cannot_be_launched_keeps_its_status_and_gets_one_line(env):
    """Named difference: the status matches; the message is HookBrake's, not a Python traceback."""
    home, work = env
    wrapped = _wrapped(["hookbrake-no-such-command-xyz"], home=home, cwd=work)
    assert wrapped.returncode in (126, 127)
    assert "Traceback" not in wrapped.stderr
    assert wrapped.stderr.count("\n") <= 1
