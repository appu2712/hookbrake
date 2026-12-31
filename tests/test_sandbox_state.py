"""The sandbox split: session files where the sandbox can write, decisions where the model cannot reach them.

A host sandbox makes everything outside the working tree read-only, so the token file a rewritten command reads has to
live in the workspace. The decision store must NOT: a guard whose loop-breaker counters, caps, budget or provenance
approvals the guarded process could edit is not a guard. These tests pin the split, the loud degradation when neither
location works, and that the model's workspace cannot stand in for the decision record.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import cli, wrapper  # noqa: E402
from hookbrake.config import HookBrakeConfig, load_config, workspace_state_dir  # noqa: E402

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the sandbox case is a POSIX read-only directory")


def _sandbox(tmp_path, monkeypatch):
    """A workspace the sandbox can write, and a global home it cannot, which is the field case."""
    workspace = tmp_path / "ws"
    (workspace / ".git").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    state = home / ".hookbrake"
    state.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.chdir(workspace)
    return workspace, state


def test_session_files_land_in_the_workspace_and_decisions_do_not(tmp_path, monkeypatch):
    workspace, state = _sandbox(tmp_path, monkeypatch)
    cfg = load_config()
    in_tree = workspace_state_dir(workspace)
    assert in_tree == workspace / ".hookbrake"
    # Writing creates it, and the workspace carries its own ignore file, so `git add -A` cannot stage the state.
    from hookbrake.autowrap import ensure_cmds_dir

    ensure_cmds_dir(in_tree / "cmds")
    assert (in_tree / ".gitignore").read_text(encoding="utf-8").strip() == "*"
    assert oct(in_tree.stat().st_mode & 0o777) == "0o700"
    # Decisions stay outside the workspace: the model's own shell must not be able to edit them.
    assert not str(cfg.db_path).startswith(str(workspace)), cfg.db_path


def test_a_token_written_for_a_sandboxed_reader_is_found_first_time(tmp_path, monkeypatch, capsys):
    """The field failure: the hook writes, the sandboxed shim looks, and the token is not where it looked."""
    workspace, state = _sandbox(tmp_path, monkeypatch)
    os.chmod(state, 0o500)                       # the sandbox's read-only global home
    try:
        payload = json.dumps({"hook_event_name": "PreToolUse", "session_id": "s1", "turn_id": "t1",
                              "tool_name": "Bash", "tool_use_id": "u1",
                              "tool_input": {"command": "echo hello"}, "cwd": str(workspace)})
        monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(payload))
        assert cli.main(["hook", "--harness", "codex"]) == 0
        out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
        rewrite = out["updatedInput"]["command"]
        token = Path(rewrite.split("--cmd-file")[-1].strip().strip("'\"")).stem if "--cmd-file" in rewrite \
            else rewrite.split()[-1]
        assert (workspace / ".hookbrake" / "cmds" / f"{token}.cmd").is_file()
        assert not (state / "cmds" / f"{token}.cmd").exists()      # nothing was written to the read-only home
        assert cli.hbw_main([token]) == 0
        assert "not in the state home resolved here" not in capsys.readouterr().err
    finally:
        os.chmod(state, 0o700)


def test_an_unopenable_store_says_which_protections_are_off(tmp_path, monkeypatch, capsys):
    """Failing open silently is not acceptable for a guard: the command runs, and the message names what is off."""
    workspace, _state = _sandbox(tmp_path, monkeypatch)
    # A session that has already rewritten a command has the directory; the degraded note is appended to it.
    from hookbrake.autowrap import ensure_cmds_dir

    ensure_cmds_dir(Path(workspace_state_dir(workspace)) / "cmds")
    monkeypatch.setattr(wrapper, "_open_state_store", lambda cfg, cwd: None)
    code = cli.main(["wrap", "--", "true"])
    err = capsys.readouterr().err
    assert code == 0                                   # the command still runs, with its own exit code
    for protection in ("loop breaker", "session caps", "project budget", "provenance gate approvals",
                       "retry control"):
        assert protection in err, err
    assert "no writable state store" in err, err
    # The degraded run is recorded where the sandbox can write, so `doctor` can show it afterwards.
    degraded = Path(workspace_state_dir(tmp_path / "ws")) / "degraded.jsonl"
    assert degraded.is_file() and "no writable state store" in degraded.read_text(encoding="utf-8")


def test_the_wrapper_keeps_the_commands_exit_code_when_state_is_unavailable(tmp_path, monkeypatch):
    _sandbox(tmp_path, monkeypatch)
    monkeypatch.setattr(wrapper, "_open_state_store", lambda cfg, cwd: None)
    assert cli.main(["wrap", "--", "sh", "-c", "exit 7"]) == 7


def test_a_sandboxed_run_opens_the_workspace_store_and_says_nothing(tmp_path, monkeypatch, capsys):
    """The field case: the global home is read-only, so the wrapper must open the workspace store instead of warning.

    This is what #67 did not do: the token moved into the workspace but the store still resolved to the global home,
    failed, and every command printed the degradation line.
    """
    workspace, state = _sandbox(tmp_path, monkeypatch)
    os.chmod(state, 0o500)
    try:
        code = cli.main(["wrap", "--", "echo", "hi"])
        err = capsys.readouterr().err
        assert code == 0
        assert "no writable state store" not in err, err
        assert (workspace / ".hookbrake" / "state.db").is_file()
        # Decisions are not here: the store the hook uses is the global one, outside the workspace.
        assert not str(load_config().db_path).startswith(str(workspace))
    finally:
        os.chmod(state, 0o700)
