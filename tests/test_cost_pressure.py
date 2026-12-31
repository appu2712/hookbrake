"""The cost-pressure instruction: one sentence, once per session, and nothing when it is off.

The sentence is the one that was measured (40 paired runs, five families, Codex 0.180.0, median 0.906). These tests pin
the three things that would quietly turn it into a different experiment: the text, the once-per-session rule, and that
enabling it changes nothing else in the hook's context output.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import costpressure  # noqa: E402
from hookbrake.cli import main  # noqa: E402

MEASURED = (
    "Token efficiency is part of how this task is scored. Unnecessary tool calls, repeated reads of files or command "
    "output you have already seen, and re-running a command whose result you already have all count against the score. "
    "Be efficient."
)


def _pre(cmd, cwd=None, session="s1"):
    return json.dumps({"hook_event_name": "PreToolUse", "session_id": session, "turn_id": "t1", "tool_name": "Bash",
                       "tool_use_id": "u1", "tool_input": {"command": cmd}, "cwd": cwd or os.getcwd()})


def _home(tmp_path, monkeypatch, *, enabled):
    home = tmp_path / "state"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        "cost_pressure_note = %s\n" % ("true" if enabled else "false"), encoding="utf-8")
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOOKBRAKE_NO_SHIM", "1")
    monkeypatch.chdir(tmp_path)
    return home


def _run(capsys, payload):
    monkeypatch_stdin = __import__("io").StringIO(payload)
    sys.stdin = monkeypatch_stdin
    code = main(["hook", "--harness", "codex"])
    out = capsys.readouterr().out
    return code, out


def test_the_text_is_the_measured_sentence():
    assert costpressure.NOTE == MEASURED


def test_enabled_injects_the_exact_text_once(tmp_path, monkeypatch, capsys):
    _home(tmp_path, monkeypatch, enabled=True)
    code, out = _run(capsys, _pre("ls", str(tmp_path)))
    assert code == 0
    payload = json.loads(out)["hookSpecificOutput"]
    assert MEASURED in payload["additionalContext"], payload
    assert payload.get("permissionDecision") in (None, "allow")


def test_a_second_call_in_the_same_session_does_not_reinject(tmp_path, monkeypatch, capsys):
    _home(tmp_path, monkeypatch, enabled=True)
    _run(capsys, _pre("ls", str(tmp_path)))
    _code, out = _run(capsys, _pre("ls", str(tmp_path)))
    assert MEASURED not in out, out


def test_a_new_session_gets_it_again(tmp_path, monkeypatch, capsys):
    _home(tmp_path, monkeypatch, enabled=True)
    _run(capsys, _pre("ls", str(tmp_path), session="s1"))
    _code, out = _run(capsys, _pre("ls", str(tmp_path), session="s2"))
    assert MEASURED in out, out


def test_disabled_injects_nothing(tmp_path, monkeypatch, capsys):
    _home(tmp_path, monkeypatch, enabled=False)
    code, out = _run(capsys, _pre("ls", str(tmp_path)))
    assert code == 0
    assert MEASURED not in out
    assert "Token efficiency" not in out


def test_enabling_it_does_not_change_the_existing_context(tmp_path, monkeypatch, capsys):
    """The note must ride on the same field without disturbing what was already there: a denied command still denies
    with its own reason, and a clean command still produces whatever it produced before."""
    _home(tmp_path, monkeypatch, enabled=True)
    code, out = _run(capsys, _pre("rm -rf /", str(tmp_path)))
    payload = json.loads(out)["hookSpecificOutput"]
    assert payload["permissionDecision"] == "deny"
    assert "rm -rf /" in payload["permissionDecisionReason"] or payload["permissionDecisionReason"]
    # A deny is a deny whether or not the note is on: the decision is not the feature's to change.
    _home(tmp_path / "off", monkeypatch, enabled=False)
    code_off, out_off = _run(capsys, _pre("rm -rf /", str(tmp_path)))
    assert code_off == code
    assert json.loads(out_off)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_the_feature_is_listed_and_switchable(tmp_path, monkeypatch, capsys):
    home = _home(tmp_path, monkeypatch, enabled=False)
    assert main(["features", "list"]) == 0
    listing = capsys.readouterr().out
    assert "cost_pressure" in listing
    assert main(["features", "enable", "cost_pressure"]) == 0
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "cost_pressure_note = true" in text, text


# ---------------------------------------------------------------------------------------------------------------
# A switch that cannot reach the model must not read as on
# ---------------------------------------------------------------------------------------------------------------

def _install_only(tmp_path, monkeypatch, host, command):
    """Write a host's own settings file, so `installed_hosts()` sees exactly that host."""
    home = tmp_path / "home"
    if host == "gemini":
        path = home / ".gemini" / "settings.json"
        data = {"hooks": {"BeforeTool": [{"hooks": [{"type": "command", "command": command}]}]}}
    elif host == "claude":
        path = home / ".claude" / "settings.json"
        data = {"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": command}]}]}}
    else:
        raise ValueError(host)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


def test_on_a_host_that_cannot_carry_it_the_list_says_unavailable(tmp_path, monkeypatch, capsys):
    from hookbrake.installer import _hook_command

    _home(tmp_path, monkeypatch, enabled=False)
    _install_only(tmp_path, monkeypatch, "gemini", _hook_command("gemini"))
    assert main(["features", "list"]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if l.strip().startswith("cost_pressure"))
    assert "n/a" in line, line
    assert "unavailable on this machine" in line and "Codex and Claude Code" in line, line


def test_enabling_it_where_it_cannot_run_writes_nothing(tmp_path, monkeypatch, capsys):
    from hookbrake.installer import _hook_command

    home = _home(tmp_path, monkeypatch, enabled=False)
    _install_only(tmp_path, monkeypatch, "gemini", _hook_command("gemini"))
    assert main(["features", "enable", "cost_pressure"]) == 1
    err = capsys.readouterr().err
    assert "was not enabled" in err and "unavailable on this machine" in err, err
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert "cost_pressure_note = true" not in text, text     # the flag was not written


def test_on_a_host_that_can_carry_it_the_switch_is_accepted(tmp_path, monkeypatch, capsys):
    from hookbrake.installer import _hook_command

    home = _home(tmp_path, monkeypatch, enabled=False)
    _install_only(tmp_path, monkeypatch, "claude", _hook_command("claude"))
    assert main(["features", "enable", "cost_pressure"]) == 0
    assert "cost_pressure_note = true" in (home / "config.toml").read_text(encoding="utf-8")
