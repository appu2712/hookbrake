"""v4: HOOKBRAKE_WRAP_MODE=stream stream-cutoff wrapper - switchable and fail-safe."""
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import pytest

from hookbrake.config import HookBrakeConfig
from hookbrake import wrapper
from hookbrake.wrapper import run_wrapped_command


def _run(cmd, tmp, mode, threshold=None):
    env = {"HOOKBRAKE_WRAP_MODE": mode}
    cfg = HookBrakeConfig(home_dir=Path(tmp) / "hb")
    if threshold is not None:
        cfg.compact_threshold_chars = threshold
    out = io.StringIO()
    err = io.StringIO()
    with mock.patch.dict(os.environ, env):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = run_wrapped_command(cmd, cwd=str(tmp), config=cfg)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def tmpdir_path(tmp_path):
    return tmp_path


def test_default_mode_is_hold(tmp_path, monkeypatch):
    monkeypatch.delenv("HOOKBRAKE_WRAP_MODE", raising=False)
    assert wrapper._wrap_mode() == "hold"


@pytest.mark.parametrize("bad", ["", "hold2", "1", "stream;rm", "stream hold"])
def test_invalid_mode_falls_back_to_hold(tmp_path, monkeypatch, bad):
    monkeypatch.setenv("HOOKBRAKE_WRAP_MODE", bad)
    assert wrapper._wrap_mode() == "hold"


def test_stream_under_cutoff_is_byte_identical(tmp_path):
    code, out, _ = _run(
        [sys.executable, "-c", "import sys; sys.stdout.write('hello\\nworld\\n')"],
        tmp_path, "stream", threshold=12000)
    assert code == 0
    assert out.replace("\r\n", "\n") == "hello\nworld\n"
    assert "hookbrake" not in out


def test_stream_over_cutoff_marks_and_digests_test_log(tmp_path):
    log_head = "FAIL test_alpha - AssertionError\n"
    body = ("x" * 200 + "\n") * 40  # ~8k chars, digestable test log
    script = (
        "import sys,time\n"
        f"sys.stdout.write({log_head!r}); sys.stdout.flush(); time.sleep(0.3)\n"
        f"sys.stdout.write({body!r}); sys.stdout.write('40 failed, 3 passed\\n')\n"
    )
    code, out, _ = _run([sys.executable, "-c", script], tmp_path, "stream", threshold=3000)
    assert code == 0
    assert "output exceeded 3,000 chars" in out
    assert out.count("FAIL test_alpha") == 1  # head streamed once, not duplicated
    assert "x" * 200 not in out.split("output exceeded")[1]  # held body not re-emitted raw
    assert "40 failed" in out  # digest keeps the failure summary


def test_stream_cutoff_honours_threshold_env(tmp_path):
    body = ("y" * 400 + "\n") * 12  # ~4.8k
    script = f"import sys; sys.stdout.write({body!r})"
    _, out_low, _ = _run([sys.executable, "-c", script], tmp_path, "stream", threshold=3000)
    assert "output exceeded 3,000 chars" in out_low
    _, out_high, _ = _run([sys.executable, "-c", script], tmp_path, "stream", threshold=12000)
    assert "output exceeded" not in out_high
    assert out_high.replace("\r\n", "\n") == body


def test_stream_preserves_exit_code(tmp_path):
    code, _, _ = _run([sys.executable, "-c", "import sys; sys.exit(3)"], tmp_path, "stream")
    assert code == 3


def test_stream_redacts_secret_split_across_pipe_reads(tmp_path):
    secret = "AKIA" + "Z" * 16
    half = len(secret) // 2
    script = (
        "import sys,time\n"
        f"sys.stdout.write({secret[:half]!r}); sys.stdout.flush(); time.sleep(0.5)\n"
        f"sys.stdout.write({secret[half:]!r} + '\\n')\n"
    )
    code, out, _ = _run([sys.executable, "-c", script], tmp_path, "stream")
    assert code == 0
    assert secret not in out


def test_stream_missing_command_matches_hold_classification(tmp_path):
    code_s, _, _ = _run(["hookbrake-no-such-command-xyz"], tmp_path, "stream")
    code_h, _, _ = _run(["hookbrake-no-such-command-xyz"], tmp_path, "hold")
    assert code_s == code_h
    assert code_s in (126, 127)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 128+signal exit convention does not exist on Windows")
def test_stream_signal_exit_is_128_plus_signal(tmp_path):
    code, _, _ = _run(
        [sys.executable, "-c", "import os,signal; os.kill(os.getpid(), signal.SIGTERM)"],
        tmp_path, "stream")
    assert code == 143


def test_hold_mode_unaffected_by_stream_addition(tmp_path):
    # hold mode still compacts a large digestable log with no streaming marker.
    log = "FAIL test_a\n" + ("y" * 400 + "\n") * 74 + "3 failed, 90 passed\n"
    script = f"import sys; sys.stdout.write({log!r})"
    code, out, _ = _run([sys.executable, "-c", script], tmp_path, "hold")
    assert code == 0
    assert "output exceeded" not in out  # no stream marker in hold mode
    assert "hookbrake" in out  # hold-mode processing still ran (footer notice or digest)


if __name__ == "__main__":
    unittest.main()
