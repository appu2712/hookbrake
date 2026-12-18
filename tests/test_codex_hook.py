import json
import os

from hookbrake.adapters import HarnessType, format_hook_decision, parse_hook_event
from hookbrake.cli import main
from hookbrake.installer import install_hooks


def _pre(cmd, cwd=None):
    return json.dumps({"hook_event_name": "PreToolUse", "session_id": "s1", "turn_id": "t1", "tool_name": "Bash",
                       "tool_use_id": "u1", "tool_input": {"command": cmd}, "cwd": cwd or os.getcwd()})


def test_parse_codex_pre_tool():
    ev = parse_hook_event(_pre("pytest -q"), harness_hint="codex")
    assert ev.harness == HarnessType.CODEX and ev.phase == "pre_tool" and ev.tool_input["command"] == "pytest -q"


def test_codex_decision_formats():
    ev = parse_hook_event(_pre("ls"), harness_hint="codex")
    code, out = format_hook_decision(ev, "deny", reason="no")
    assert code == 0 and json.loads(out)["hookSpecificOutput"] == {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "no"}
    code, out = format_hook_decision(ev, "allow", rewritten_args={"command": "x"})
    assert json.loads(out)["hookSpecificOutput"]["updatedInput"] == {"command": "x"}
    assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert format_hook_decision(ev, "allow") == (0, "")


def test_install_codex_idempotent_and_keeps_other_hooks(tmp_path):
    p = tmp_path / ".codex" / "hooks.json"
    p.parent.mkdir()
    p.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}]}}))
    install_hooks(codex=True, project_dir=tmp_path)
    install_hooks(codex=True, project_dir=tmp_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    assert len(data["hooks"]["PreToolUse"]) == 2
    assert "hook --harness codex" in json.dumps(data)
    install_hooks(codex=True, uninstall=True, project_dir=tmp_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    assert len(data["hooks"]["PreToolUse"]) == 1 and "echo mine" in json.dumps(data)


def test_codex_hook_rewrites_bash_through_wrap(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(_pre("echo hi", str(tmp_path))))
    assert main(["hook", "--harness", "codex"]) == 0
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow" and "wrap" in out["updatedInput"]["command"]
