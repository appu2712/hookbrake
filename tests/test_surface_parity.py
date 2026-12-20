"""The same captured output must get the same decision from every surface that offers it.

Directive 01.7 asks for parity between the standalone command, the wrapper and the hook, asserting differences only where
the contract explicitly differs. These tests drive the real CLI for each surface on one recorded capture.

Two differences are legitimate and are tested as such rather than smoothed away:

* a host envelope. A hook answers in the host's protocol; the payload inside it must still match the command.
* a recovery route. A render that replaces the raw text may only be installed when the original is stored and named, so
  the standalone command keeps the raw text unless it is asked to save the original. With `--save-artifacts` it agrees
  with the wrapper exactly.

Found while writing these: `hookbrake compact --threshold 500` declined a 5,869-character test log that the compactor
itself compacts at that threshold, because the command also applied `digest_min_chars` (10,000) as a floor.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt"
PY_EXE = sys.executable


def _env(home: Path, **config: object) -> dict:
    home.mkdir(parents=True, exist_ok=True)
    (home / "art").mkdir(exist_ok=True)
    settings = {"compact_threshold_chars": 500, "digest_min_chars": 0, "command_aware_compaction": "false",
                "artifacts_dir": json.dumps(str(home / "art")), **config}
    (home / "config.toml").write_text("".join(f"{k} = {v}\n" for k, v in settings.items()))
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


def test_with_a_stored_original_the_command_and_the_wrapper_install_the_same_payload(tmp_path):
    env = _env(tmp_path / "home")
    # `cat` is not a command on Windows, and `bash` there is WSL: the child writes the bytes in Python.
    wrapped = _run(["wrap", "--", PY_EXE, "-c",
                    "import sys;sys.stdout.buffer.write(open(sys.argv[1],'rb').read())", str(FIXTURE)], env)
    standalone = _run(["compact", str(FIXTURE), "--save-artifacts", "--json"], env)
    assert wrapped.returncode == 0 and standalone.returncode == 0, wrapped.stderr + standalone.stderr
    result = json.loads(standalone.stdout)
    assert result["was_compacted"] is True and result["handle"], "a render must ship a way back to the raw text"
    assert wrapped.stdout.strip() == result["text"].strip(), (
        "the same capture with a recovery route available must produce the same payload on both local surfaces")


def test_without_a_stored_original_the_command_keeps_the_raw_text(tmp_path):
    """No way back means no render that drops the original: the command must not install one."""
    env = _env(tmp_path / "home")
    out = _run(["compact", str(FIXTURE), "--json"], env)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    assert result["handle"] is None
    assert "diagnostics" not in result["strategy"], result["strategy"]
    assert "1 failed, 59 passed" in result["text"], "the raw failure evidence survives when nothing is stored"


def test_the_hook_delivers_the_same_payload_as_the_standalone_command(tmp_path):
    """The envelope is the documented difference; the payload inside it is not allowed to differ."""
    env = _env(tmp_path / "home")
    event = {"hook_event_name": "PostToolUse", "session_id": "parity-1", "tool_name": "Bash",
             "tool_response": {"stdout": FIXTURE.read_text(encoding='utf-8'), "stderr": "", "exitCode": 1},
             "cwd": str(tmp_path)}
    hook = _run(["hook"], env, input=json.dumps(event))
    standalone = _run(["compact", str(FIXTURE), "--save-artifacts", "--json"], env)
    assert hook.returncode == 0 and standalone.returncode == 0, hook.stderr + standalone.stderr
    envelope = json.loads(hook.stdout)["hookSpecificOutput"]
    assert envelope["hookEventName"] == "PostToolUse"
    result = json.loads(standalone.stdout)
    assert envelope["updatedToolOutput"].strip() == result["text"].strip(), (
        "the hook and the command must install the same payload for the same capture")
