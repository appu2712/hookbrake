"""The same captured output must get the same decision from every surface that offers it.

Directive 01.7 asks for parity between the standalone command, the wrapper and the hook, asserting differences only where
the host contract explicitly differs. These tests drive the real CLI for each surface on one recorded capture, so a
divergence is a product defect rather than a modelling choice.

Found while writing them: `hookbrake compact --threshold 500` declined a 5,869-character test log that the compactor
itself compacts at that threshold, because the command also applied the unrelated `digest_min_chars` default (10,000) as
a floor. An explicit threshold is a statement about this invocation and must not be silently overridden.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt"
PY_EXE = sys.executable


def _env(home: Path, **config: object) -> dict:
    home.mkdir(parents=True, exist_ok=True)
    if config:
        (home / "config.toml").write_text("".join(f"{k} = {v}\n" for k, v in config.items()))
    return {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOOKBRAKE_HOME": str(home)}


def _run(args, env, **kwargs):
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", *args], env=env, capture_output=True, text=True,
                          timeout=120, **kwargs)


def test_compact_command_honours_an_explicit_threshold(tmp_path):
    env = _env(tmp_path / "home")
    out = _run(["compact", str(FIXTURE), "--threshold", "500", "--json"], env)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    assert result["original_chars"] == 5869
    assert result["was_compacted"] is True, (
        "the compactor compacts this payload at threshold 500; the command must not decline it because of a different "
        "setting it was never asked to apply")
    assert result["final_chars"] < result["original_chars"]
    assert "1 failed, 59 passed" in result["text"], "the failure summary is the reason the log is worth keeping"


@pytest.mark.xfail(strict=True, reason=(
    "known divergence: the wrapper renders a diagnostics digest (932 chars) where the standalone command renders "
    "test_output+log_dedup+head_tail (1029 chars) for the same capture. Both surfaces are local CLI surfaces, so no "
    "host contract explains the difference. Recorded here rather than smoothed over; fixing it is a pipeline change."))
def test_the_wrapper_and_the_compact_command_agree_on_an_equivalent_capture(tmp_path):
    """With command-aware selection off, the two surfaces must install identical text.

    Command-aware selection is the one difference the surfaces are allowed to have: the wrapper knows which command
    produced the output and the standalone command does not. Turning it off isolates the payload, and any remaining
    difference is a defect.
    """
    env = _env(tmp_path / "home", compact_threshold_chars=500, digest_min_chars=0, command_aware_compaction="false")
    wrapped = _run(["wrap", "--", "bash", "-c", f"cat {FIXTURE}"], env)
    standalone = _run(["compact", str(FIXTURE), "--json"], env)
    assert wrapped.returncode == 0 and standalone.returncode == 0
    result = json.loads(standalone.stdout)
    assert result["was_compacted"] is True
    assert wrapped.stdout.strip() == result["text"].strip(), (
        "the same captured output must produce the same payload from the wrapper and from the standalone command")


@pytest.mark.xfail(strict=True, reason=(
    "same divergence as the wrapper: the hook installs the diagnostics digest, the standalone command installs the "
    "test-output digest for the same capture. The envelope is the documented difference; the payload is not."))
def test_the_hook_delivers_the_same_payload_as_the_standalone_command(tmp_path):
    """The hook answers in the host's envelope, and the payload inside it must be the one the command produces.

    The envelope is the documented difference between the surfaces - a hook has to speak the host's protocol - but the
    text it installs is not allowed to differ from what the same capture produces on the command line.
    """
    env = _env(tmp_path / "home", compact_threshold_chars=500, digest_min_chars=0, command_aware_compaction="false")
    event = {"hook_event_name": "PostToolUse", "session_id": "parity-1", "tool_name": "Bash",
             "tool_response": {"stdout": FIXTURE.read_text(encoding="utf-8"), "stderr": "", "exitCode": 1},
             "cwd": str(tmp_path)}
    hook = _run(["hook"], env, input=json.dumps(event))
    standalone = _run(["compact", str(FIXTURE), "--json"], env)
    assert hook.returncode == 0 and standalone.returncode == 0, hook.stderr + standalone.stderr
    envelope = json.loads(hook.stdout)["hookSpecificOutput"]
    assert envelope["hookEventName"] == "PostToolUse"
    result = json.loads(standalone.stdout)
    assert result["was_compacted"] is True
    assert envelope["updatedToolOutput"].strip() == result["text"].strip(), (
        "the hook and the command must install the same payload for the same capture")
