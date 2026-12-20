"""P01: the streaming wrapper keeps stderr on stderr.

The hold path already kept the two streams apart (fifth directive, milestone 4). The streaming path still started the
child with `stderr=subprocess.STDOUT`, so a command's diagnostics arrived on its stdout and the wrapper asserted that
a command's stderr is its stdout, which is the same defect B4 was about one layer up.

A merged stream also makes the exit status ambiguous in the way that matters: a command that writes a warning to
stderr and exits 0 looked, to anything reading the merged text, like a command that had failed.
"""
from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake.config import HookBrakeConfig  # noqa: E402
from hookbrake.wrapper import run_wrapped_command  # noqa: E402

CHILD = "import sys; print('OUT-LINE'); print('ERR-LINE', file=sys.stderr); sys.exit(0)"


def _run(tmp_path: Path, mode: str):
    cfg = HookBrakeConfig(home_dir=tmp_path)
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": mode, "HOOKBRAKE_DISABLE": ""}), \
            redirect_stdout(out), redirect_stderr(err):
        rc = run_wrapped_command([sys.executable, "-c", CHILD], session_id="p01-stream",
                                 cwd=str(tmp_path), config=cfg)
    return rc, out.getvalue(), err.getvalue()


def test_stream_mode_keeps_the_two_streams_apart(tmp_path):
    rc, out, err = _run(tmp_path, "stream")
    assert rc == 0, f"a command that exited 0 came back as {rc}"
    assert "OUT-LINE" in out
    assert "ERR-LINE" not in out, "stderr was merged into stdout on the streaming path"
    assert "ERR-LINE" in err
    assert "OUT-LINE" not in err


def test_hold_mode_keeps_the_two_streams_apart(tmp_path):
    rc, out, err = _run(tmp_path, "hold")
    assert rc == 0
    assert "OUT-LINE" in out
    assert "ERR-LINE" not in out, "stderr was merged into stdout on the hold path"
    assert "ERR-LINE" in err


def test_a_warning_on_stderr_does_not_turn_a_success_into_a_failure(tmp_path):
    """B4's rule, on the streaming path: the exit status is the process's, not an inference from the text."""
    rc, out, err = _run(tmp_path, "stream")
    assert rc == 0
    assert "ERR-LINE" in err, "the warning vanished instead of staying on stderr"
