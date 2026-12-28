"""The three guard states: installed, a host actually ran it, and a rewrite it issued actually ran.

The failure this file exists for is today's savings batch: the Codex hook was installed and the host never loaded it,
and every report looked the same as a working install. Each state is proved separately here, and each test that could
pass on a false positive asserts the false positive is impossible.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import cli, hostcheck as hc, installer  # noqa: E402
from hookbrake.autowrap import rewrite_run_command  # noqa: E402
from hookbrake.state import StateStore  # noqa: E402

DENY = ("import json,sys;sys.stdin.read();print(json.dumps({'hookSpecificOutput':"
        "{'hookEventName':'PreToolUse','permissionDecision':'deny',"
        "'permissionDecisionReason':'HookBrake: probe'}}))")


def _denying_hook() -> str:
    """An installed command in the launcher shape, which is the only shape the settings reader accepts."""
    return f'"{sys.executable}" -c "from hookbrake.cli import main;{DENY}" hook --harness claude'


def _write_settings(home: Path, command: str, host: str = "claude") -> Path:
    if host == "claude":
        path = home / ".claude" / "settings.json"
        data = {"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": command}]}]}}
    else:  # codex
        path = home / ".codex" / "hooks.json"
        data = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------------------------------------------
# State 1: installed
# ---------------------------------------------------------------------------------------------------------------

def test_installed_state_matches_this_builds_own_command(tmp_path):
    home = tmp_path / "home"
    _write_settings(home, installer._hook_command("claude"))
    state = hc.installed_state("claude", home)
    assert state["state"] == hc.INSTALLED, state
    assert "hook --harness claude" in state["evidence"]


def test_installed_state_reports_a_stale_command_as_its_own_state(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _write_settings(home, installer._hook_command("claude"))
    monkeypatch.setattr(installer, "_hook_command", lambda harness: _denying_hook() + " --newer")
    state = hc.installed_state("claude", home)
    assert state["state"] == hc.STALE_COMMAND, state
    assert "this build writes" in state["evidence"]


def test_installed_state_says_not_installed_when_the_settings_do_not_mention_us(tmp_path):
    state = hc.installed_state("claude", tmp_path / "home")
    assert state["state"] == hc.NOT_INSTALLED_STATE, state


def test_a_fresh_install_is_installed_and_host_not_verified(tmp_path):
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir()
    installer.install_hooks(claude=True, home_override=home, project_dir=project)
    states = hc.guard_states("claude", home)
    assert states["installed"]["state"] == hc.INSTALLED, states["installed"]
    # The rule this test exists for: no tick without evidence. Nothing has run the hook, so the host half is unproven.
    assert states["host_run"]["state"] == hc.HOST_UNSEEN, states["host_run"]
    assert "no host session" in states["host_run"]["evidence"]


# ---------------------------------------------------------------------------------------------------------------
# State 2: a host actually ran it
# ---------------------------------------------------------------------------------------------------------------

def test_a_probe_does_not_produce_a_host_run(tmp_path):
    """CDX-02: our own install probe must never look like the host having loaded the hook."""
    home = tmp_path / "home"
    _write_settings(home, _denying_hook())
    result = hc.offline_check("claude", tmp_path / "state", project_dir=tmp_path, user_home=home)
    assert result.get("proven") is True, result          # the probe did its job
    assert hc.host_run_state("claude", home)["state"] == hc.HOST_UNSEEN, hc.host_run_state("claude", home)


def test_a_host_run_is_recorded_with_its_session_and_kind(tmp_path):
    home = tmp_path / "home"
    hc.record_hook_seen("codex", home, session="abc123", kind="session-start")
    state = hc.host_run_state("codex", home)
    assert state["state"] == hc.HOST_SEEN
    assert state["session"] == "abc123"
    assert state["kind"] == "session-start"
    assert "session-start" in state["evidence"]


# ---------------------------------------------------------------------------------------------------------------
# State 3: a rewrite was issued and the wrapped command ran
# ---------------------------------------------------------------------------------------------------------------

def _store(tmp_path: Path) -> StateStore:
    return StateStore(tmp_path / "state.db")


def test_a_rewrite_issued_without_a_run_is_not_applied(tmp_path):
    store = _store(tmp_path)
    store.record_metric(session_id="codex-s1", event_type="rewrite_issued", reason="codex")
    evidence = store.rewrite_evidence()
    assert evidence["state"] == "issued-never-ran", evidence
    assert "no wrapped command has run" in evidence["evidence"]


def test_a_wrapped_run_without_an_issued_rewrite_is_its_own_state(tmp_path):
    store = _store(tmp_path)
    store.record_metric(session_id="codex-s1", event_type="wrap_ran", reason="cmd-file")
    evidence = store.rewrite_evidence()
    assert evidence["state"] == "ran-no-rewrite", evidence


def test_a_rewrite_and_its_run_under_one_session_is_applied(tmp_path):
    store = _store(tmp_path)
    store.record_metric(session_id="codex-s1", event_type="rewrite_issued", reason="codex")
    store.record_metric(session_id="codex-s1", event_type="wrap_ran", reason="cmd-file")
    assert store.rewrite_evidence()["state"] == "applied"


def test_a_run_under_a_different_session_does_not_complete_the_join(tmp_path):
    """The join is on the session id. A run recorded under the wrap scope is not evidence for a rewrite issued to a
    host session, and treating it as such is how "issued" would silently become "applied"."""
    store = _store(tmp_path)
    store.record_metric(session_id="codex-s1", event_type="rewrite_issued", reason="codex")
    store.record_metric(session_id="wrap-other", event_type="wrap_ran", reason="cmd-file")
    assert store.rewrite_evidence()["state"] == "issued-never-ran"


def test_no_rewrite_yet_is_its_own_state(tmp_path):
    assert _store(tmp_path).rewrite_evidence()["state"] == "none"


# ---------------------------------------------------------------------------------------------------------------
# The join survives the shim: the token carries the session it was issued under
# ---------------------------------------------------------------------------------------------------------------

def test_the_rewrite_saves_the_session_beside_the_token(tmp_path):
    cmds = tmp_path / "cmds"
    new = rewrite_run_command({"CommandLine": "echo hi"}, session_id="codex-s7", cmds_dir=cmds)
    assert new, "the rewrite should have been produced"
    token = Path(new["CommandLine"].split()[-1].strip("'\"")).stem
    assert (cmds / f"{token}.cmd").is_file()
    assert (cmds / f"{token}.session").read_text(encoding="utf-8") == "codex-s7"


def test_hbw_uses_the_saved_session(tmp_path, monkeypatch):
    state = tmp_path / "state"
    cmds = state / "cmds"
    new = rewrite_run_command({"CommandLine": "echo hi"}, session_id="codex-s9", cmds_dir=cmds)
    token = Path(new["CommandLine"].split()[-1].strip("'\"")).stem
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    seen = {}

    def fake_main(argv):
        seen["argv"] = list(argv)
        return 0

    monkeypatch.setattr(cli, "main", fake_main)
    assert cli.hbw_main([token]) == 0
    assert seen["argv"][:2] == ["wrap", "--session"]
    assert seen["argv"][2] == "codex-s9", seen["argv"]
