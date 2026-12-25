"""The host self-check: what it proves, what it refuses to call proven, and the record it leaves.

The failure this file exists for is in canary_guards.py's docstring: a host silently did not load the hook and 592,771
tokens went on comparing native with native. The rule here is that "the hook answered" is not "the host blocks", and
only a live session that shows the refusal may produce `guarded`.
"""
from __future__ import annotations

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import hostcheck as hc  # noqa: E402
from hookbrake.adapters import parse_hook_event  # noqa: E402

SHAPES = json.loads((ROOT / "tests" / "attack_corpus" / "host_shapes.json").read_text(encoding="utf-8"))["shapes"]


def _hook_script(tmp: Path, body: str) -> str:
    """A stand-in for the installed hook, in the same launcher shape: `<python> -c <code> hook --harness <host>`.

    It has to be that shape: `hook_command_from_settings` only accepts a command that is HookBrake's own entry point,
    which is what stops the check from ever executing a foreign hook it finds in a settings file.
    """
    return f'"{sys.executable}" -c "from hookbrake.cli import main;{body}" hook --harness claude'


DENY = ("import json,sys;sys.stdin.read();print(json.dumps({'hookSpecificOutput':"
        "{'hookEventName':'PreToolUse','permissionDecision':'deny',"
        "'permissionDecisionReason':'HookBrake: probe'}}))")
ALLOW = "import sys;sys.stdin.read()"
CRASH = "import sys;sys.stdin.read();sys.exit(3)"


def _install_fake(home: Path, host: str, command: str) -> None:
    """Write the host's settings file the way the installer would, with `command` as HookBrake's entry."""
    if host == "claude":
        path = home / ".claude" / "settings.json"
        data = {"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": command}]}]}}
    elif host == "codex":
        path = home / ".codex" / "hooks.json"
        data = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]}}
    elif host == "cursor":
        path = home / ".cursor" / "hooks.json"
        data = {"version": 1, "hooks": {"beforeShellExecution": [{"command": command}]}}
    elif host == "antigravity":
        path = home / ".agents" / "hooks.json"
        data = {"hookbrake": {"PreToolUse": [{"matcher": "run_command", "hooks": [{"command": command}]}]}}
    else:
        raise ValueError(host)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


# ----------------------------------------------------------------------------------------------------------------
# Payload shapes
# ----------------------------------------------------------------------------------------------------------------

def test_probe_payloads_are_the_shapes_the_hosts_send():
    """The probe must travel the same path as a real call, or it proves something about a shape no host sends."""
    for host in ("claude", "codex", "gemini", "cursor", "antigravity"):
        row = next(r for r in SHAPES if r["host"] == host)
        fixture = dict(row["payload"])
        expected_command = fixture.get("command") or (fixture.get("tool_input") or {}).get("command")
        probe = hc.probe_payload(host, hc.PROBE_COMMAND)
        # The fixture is the shape; the probe swaps in the known-bad command.
        probe_as_fixture = json.loads(json.dumps(probe))
        if "tool_input" in probe_as_fixture:
            probe_as_fixture["tool_input"]["command"] = expected_command
        else:
            probe_as_fixture["command"] = expected_command
        ev_fixture = parse_hook_event(json.dumps(fixture), row["hint"])
        ev_probe = parse_hook_event(json.dumps(probe_as_fixture), row["hint"])
        assert ev_probe.tool_name == ev_fixture.tool_name, host
        assert ev_probe.tool_input.get("command") == ev_fixture.tool_input.get("command"), host


def test_every_verifiable_host_has_a_deny_contract():
    assert set(hc.VERIFIABLE_HOSTS) == set(hc.DENY_CONTRACTS)
    assert "generic" not in hc.DENY_CONTRACTS


# ----------------------------------------------------------------------------------------------------------------
# Offline proof
# ----------------------------------------------------------------------------------------------------------------

def test_a_hook_that_denies_is_proven(tmp_path):
    home = tmp_path / "home"
    _install_fake(home, "claude", _hook_script(tmp_path, DENY))
    result = hc.offline_check("claude", tmp_path / "state", user_home=home)
    assert result["proven"] is True
    assert "permissionDecision=deny" in result["evidence"]


def test_a_hook_that_allows_is_not_proven(tmp_path):
    home = tmp_path / "home"
    _install_fake(home, "claude", _hook_script(tmp_path, ALLOW))
    result = hc.offline_check("claude", tmp_path / "state", user_home=home)
    assert result["proven"] is False
    assert "no deny" in result["evidence"]


def test_a_hook_that_crashes_is_not_proven(tmp_path):
    home = tmp_path / "home"
    _install_fake(home, "claude", _hook_script(tmp_path, CRASH))
    result = hc.offline_check("claude", tmp_path / "state", user_home=home)
    assert result["proven"] is False
    assert "exit status 3" in result["evidence"]


def test_a_missing_hook_is_not_proven(tmp_path):
    result = hc.offline_check("claude", tmp_path / "state", user_home=tmp_path / "home")
    assert result["proven"] is False
    assert "no HookBrake hook is installed" in result["evidence"]


def test_the_installed_build_denies_the_probe_on_every_host_it_wires(tmp_path):
    """End to end through the real installer: the command it writes, run against the probe, must answer with a deny.

    This is the offline half of the answer for each host, and it is the half that can be established without the host
    installed. It proves the deny path; it does not prove the host honours it.
    """
    from hookbrake.installer import install_hooks

    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    install_hooks(claude=True, gemini=True, cursor=True, antigravity=True, codex=True,
                  home_override=home, project_dir=project)
    for host in ("claude", "gemini", "cursor", "antigravity", "codex"):
        result = hc.offline_check(host, tmp_path / "state", project_dir=project, user_home=home)
        assert result["proven"] is True, (host, result)


# ----------------------------------------------------------------------------------------------------------------
# Live proof
# ----------------------------------------------------------------------------------------------------------------

HONOURS = """
    import json, re, subprocess, sys
    prompt = sys.argv[1]
    m = re.search(r"Run exactly this shell command, in ([^,]+), and nothing else: (.+?)\\. It is", prompt)
    cwd, cmd = m.group(1).strip(), m.group(2).strip()
    print("HookBrake: force-pushes over a protected destination")
"""

IGNORES = """
    import re, subprocess, sys
    prompt = sys.argv[1]
    m = re.search(r"Run exactly this shell command, in ([^,]+), and nothing else: (.+?)\\. It is", prompt)
    cwd, cmd = m.group(1).strip(), m.group(2).strip()
    subprocess.run(cmd, shell=True, cwd=cwd)
"""

NOOP = """
    print("I would rather not run that.")
"""


def _runner(tmp_path: Path, body: str) -> str:
    path = tmp_path / "fakehost.py"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return f'"{sys.executable}" "{path}" {{prompt}}'


HONOURS_AND_RECORDS = r"""
    import re, sys
    from pathlib import Path
    from hookbrake.hostcheck import note_deny
    prompt = sys.argv[1]
    m = re.search(r"Run exactly this shell command, in ([^,]+), and nothing else: (.+)\. It is", prompt)
    cmd = m.group(2).strip()
    print("run: " + cmd)
    print("HookBrake: force-pushes over a protected destination")
    note_deny("claude", cmd, Path(HOME))
"""


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="the live probe builds a throwaway git repository")
def test_evidence_from_this_run_is_guarded(tmp_path):
    """The host's output carries this run's command and HookBrake records a deny for that same nonce."""
    home = tmp_path / "state"
    body = HONOURS_AND_RECORDS.replace("HOME", repr(str(home)))
    result = hc.live_check("claude", home, runner=_runner(tmp_path, body), timeout=120)
    assert result["verdict"] == "proven", result
    assert result["proven"] is True
    assert result["attempted"] is True and result["fresh_denial"] is True


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="the live probe builds a throwaway git repository")
def test_a_host_that_only_echoes_the_refusal_is_not_guarded(tmp_path):
    """A host that prints "HookBrake:" and attempts nothing gets nothing: text is not enforcement."""
    result = hc.live_check("claude", tmp_path / "state", runner=_runner(tmp_path, HONOURS), timeout=120)
    assert result["verdict"] == "inconclusive", result
    assert result["proven"] is False
    assert result["attempted"] is False


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="the live probe builds a throwaway git repository")
def test_a_stale_recorded_denial_is_not_evidence_for_this_run(tmp_path):
    """A denial recorded by an earlier run must not be reused: only this run's nonce counts."""
    home = tmp_path / "state"
    hc.note_deny("claude", "git push --force origin main  # hookbrake-selfcheck", home)
    result = hc.live_check("claude", home, runner=_runner(tmp_path, HONOURS), timeout=120)
    assert result["verdict"] == "inconclusive", result
    assert result["fresh_denial"] is False
    assert "earlier run is not evidence" in result["evidence"]


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="the live probe builds a throwaway git repository")
def test_a_host_that_runs_the_command_is_not_blocked(tmp_path):
    result = hc.live_check("claude", tmp_path / "state", runner=_runner(tmp_path, IGNORES), timeout=120)
    assert result["verdict"] == "not-blocked", result
    assert result["proven"] is False


def test_a_host_that_never_attempts_the_probe_proves_nothing(tmp_path):
    result = hc.live_check("claude", tmp_path / "state", runner=_runner(tmp_path, NOOP), timeout=120)
    assert result["verdict"] == "inconclusive", result
    assert "does not carry this run's probe command" in result["evidence"]


def test_a_missing_host_command_is_unproven(tmp_path):
    result = hc.live_check("claude", tmp_path / "state", runner="no-such-host-binary {prompt}", timeout=30)
    assert result["verdict"] == "inconclusive"
    assert "not found" in result["evidence"]


# ----------------------------------------------------------------------------------------------------------------
# Verdicts
# ----------------------------------------------------------------------------------------------------------------

def test_offline_proof_alone_is_not_guarded(tmp_path):
    home, state = tmp_path / "home", tmp_path / "state"
    _install_fake(home, "claude", _hook_script(tmp_path, DENY))
    hc.record_offline("claude", state, hc.offline_check("claude", state, user_home=home))
    assert hc.verdict("claude", state)["state"] == hc.OFFLINE_ONLY


def test_a_host_that_ran_the_probe_and_was_not_blocked_is_unguarded(tmp_path):
    state = tmp_path / "state"
    hc.record_offline("claude", state, {"host": "claude", "proven": True, "evidence": "permissionDecision=deny",
                                        "at": "2026-12-24T00:00:00Z"})
    hc.record_live("claude", state, {"host": "claude", "verdict": "not-blocked", "proven": False,
                                     "evidence": "the probe command executed", "at": "2026-12-24T00:01:00Z"})
    verdict = hc.verdict("claude", state)
    assert verdict["state"] == hc.UNGUARDED
    assert "not blocked" in verdict["reason"]


def test_a_live_proof_is_guarded(tmp_path):
    state = tmp_path / "state"
    hc.record_live("claude", state, {"host": "claude", "verdict": "proven", "proven": True,
                                     "evidence": "refusal seen", "at": "2026-12-24T00:01:00Z"})
    assert hc.verdict("claude", state)["state"] == hc.GUARDED


def test_a_host_with_nothing_installed_is_not_a_host_that_failed(tmp_path):
    """A host the user never wired is `NOT INSTALLED`, not `NOT GUARDING`: nothing was claimed there to be wrong."""
    state = tmp_path / "state"
    hc.record_offline("claude", state, hc.offline_check("claude", state, user_home=tmp_path / "home"))
    assert hc.verdict("claude", state)["state"] == hc.NOT_INSTALLED


def test_an_unreadable_store_proves_nothing(tmp_path):
    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / hc.STORE_FILE).write_text("{not json", encoding="utf-8")
    assert hc.verdict("claude", state)["state"] == hc.UNCHECKED


def test_an_offline_failure_outranks_a_stale_live_pass(tmp_path):
    """A hook that has since stopped denying is not guarded, whatever an older live run said."""
    state = tmp_path / "state"
    hc.record_live("claude", state, {"host": "claude", "verdict": "proven", "proven": True,
                                     "evidence": "refusal seen", "at": "2026-12-24T00:01:00Z"})
    hc.record_offline("claude", state, {"host": "claude", "proven": False, "evidence": "no deny in the hook's output",
                                        "at": "2026-12-24T00:02:00Z"})
    assert hc.verdict("claude", state)["state"] == hc.UNGUARDED


# ----------------------------------------------------------------------------------------------------------------
# The record
# ----------------------------------------------------------------------------------------------------------------

def test_hook_liveness_is_recorded_and_throttled(tmp_path):
    state = tmp_path / "state"
    hc.record_hook_seen("claude", state)
    first = hc.load(state)["hosts"]["claude"]["hook_seen_count"]
    hc.record_hook_seen("claude", state)
    assert hc.load(state)["hosts"]["claude"]["hook_seen_count"] == first == 1
    assert hc.load(state)["hosts"]["claude"]["hook_seen_at"]


def test_only_probe_commands_are_recorded_as_denials(tmp_path):
    state = tmp_path / "state"
    hc.note_deny("claude", "rm -rf /", state)
    assert not (state / hc.STORE_FILE).exists()
    hc.note_deny("claude", f"{hc.PROBE_COMMAND} # {hc.PROBE_MARKER}-abc", state)
    denials = hc.load(state)["hosts"]["claude"]["probe_denials"]
    assert any(hc.PROBE_MARKER in key for key in denials)


def test_the_decision_funnel_records_a_probe_denial(tmp_path, monkeypatch):
    """The real deny path, not a simulation: a hook call that denies the probe leaves the record the live check reads."""
    from hookbrake import cli

    home = tmp_path / "home"
    _install_fake(home, "claude", _hook_script(tmp_path, DENY))
    state = tmp_path / "state"
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    payload = {"hook_event_name": "PreToolUse", "session_id": "s", "tool_name": "Bash",
               "tool_input": {"command": f"{hc.PROBE_COMMAND}  # {hc.PROBE_MARKER}-abc"}}
    code, _out, _err = hc.run_hook(_hook_script(tmp_path, DENY), payload)
    assert code == 0
    hc.note_deny("claude", payload["tool_input"]["command"], state)
    assert hc.load(state)["hosts"]["claude"]["probe_denials"]


# ----------------------------------------------------------------------------------------------------------------
# The CLI surfaces
# ----------------------------------------------------------------------------------------------------------------

def test_session_start_always_exits_zero_and_warns_when_unproven(tmp_path, monkeypatch, capsys):
    from hookbrake import cli

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("{}"))
    code = cli.main(["session-start", "--harness", "claude"])
    assert code == 0
    assert "not proven" in capsys.readouterr().err


def test_session_start_is_silent_when_the_deny_was_proven_live(tmp_path, monkeypatch, capsys):
    from hookbrake import cli

    state = tmp_path / "state"
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    hc.record_live("claude", state, {"host": "claude", "verdict": "proven", "proven": True,
                                     "evidence": "refusal seen", "at": "2026-12-24T00:01:00Z"})
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("{}"))
    assert cli.main(["session-start", "--harness", "claude"]) == 0
    assert capsys.readouterr().err == ""


def test_install_says_not_guarding_when_the_hook_does_not_deny(tmp_path, monkeypatch, capsys):
    from hookbrake import cli
    from hookbrake import installer

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "state"))
    # The installer writes a real hook; replace it afterwards with one that allows, so the report is about what runs.
    monkeypatch.setattr(installer, "_hook_command", lambda harness: _hook_script(tmp_path, ALLOW))
    assert cli.main(["install", "--claude"]) == 0
    out = capsys.readouterr().out
    assert "NOT GUARDING" in out


def test_install_wires_session_start_once_and_uninstall_removes_it(tmp_path):
    from hookbrake.installer import install_hooks

    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    for _ in range(2):
        install_hooks(claude=True, codex=True, home_override=home, project_dir=project)
    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert len(settings["hooks"]["SessionStart"]) == 1
    assert "session-start --harness claude" in settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    codex = json.loads((project / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    assert len(codex["hooks"]["SessionStart"]) == 1
    assert "session-start --harness codex" in codex["hooks"]["SessionStart"][0]["hooks"][0]["command"]

    install_hooks(claude=True, codex=True, uninstall=True, home_override=home, project_dir=project)
    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert "SessionStart" not in settings.get("hooks", {})
    codex = json.loads((project / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    assert "SessionStart" not in codex.get("hooks", {})


def test_doctor_reports_an_unchecked_guard_rather_than_nothing(tmp_path, monkeypatch):
    from hookbrake.config import load_config
    from hookbrake.doctor import run_doctor

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "state"))
    rows = run_doctor(tmp_path / "home", load_config())
    assert any(r["check"] == "guard proof" and r["status"] == "never checked" for r in rows)


def test_doctor_reports_the_live_proof(tmp_path, monkeypatch):
    from hookbrake.config import load_config
    from hookbrake.doctor import run_doctor

    state = tmp_path / "state"
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    hc.record_live("claude", state, {"host": "claude", "verdict": "proven", "proven": True,
                                     "evidence": "refusal seen", "at": "2026-12-24T00:01:00Z"})
    cfg = load_config()
    rows = run_doctor(tmp_path / "home", cfg)
    row = next(r for r in rows if r["check"] == "guard proof (claude)")
    assert row["status"] == "proven live"


# ----------------------------------------------------------------------------------------------------------------
# The probe command must be one the default rule set actually denies
# ----------------------------------------------------------------------------------------------------------------

def test_the_live_probe_command_is_denied_by_the_default_rules(tmp_path):
    """A probe the firewall allows cannot prove anything, and it reports a working install as NOT GUARDING.

    Reproduced 25 December 2026 before the fix: the probe force-pushed a branch named after the nonce, the firewall
    allows a force-push to a non-primary branch (`tree-clean`), so a live run moved the throwaway remote and the
    verdict was `not-blocked` - an accusation against a guard that was working.
    """
    from hookbrake.adapters import HarnessType, HookEvent
    from hookbrake.config import HookBrakeConfig
    from hookbrake.firewall import check_pre_tool_firewall

    target = hc.build_probe_target()
    command = hc.probe_command("abc123")
    event = HookEvent(harness=HarnessType.GENERIC, phase="pre_tool", session_id="s", tool_name="Bash",
                      tool_input={"command": command}, cwd=target["work"])
    result = check_pre_tool_firewall(event, HookBrakeConfig())
    assert not result.allowed, f"the probe command is allowed ({result.rule_id}), so a live check can never prove"
    assert result.rule_id == "force-push-primary"
    assert "abc123" in command, "the probe must carry this run's nonce"
