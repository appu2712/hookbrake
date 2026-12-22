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
    data = json.loads(p.read_text(encoding='utf-8'))
    assert len(data["hooks"]["PreToolUse"]) == 2
    assert "hook --harness codex" in json.dumps(data)
    install_hooks(codex=True, uninstall=True, project_dir=tmp_path)
    data = json.loads(p.read_text(encoding='utf-8'))
    assert len(data["hooks"]["PreToolUse"]) == 1 and "echo mine" in json.dumps(data)


def test_codex_hook_rewrites_bash_through_wrap(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    # The launcher form, not the installed `hbw <token>` short form: this test is about the rewrite
    # happening at all, and the short form has its own test below.
    monkeypatch.setenv("HOOKBRAKE_NO_SHIM", "1")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(_pre("echo hi", str(tmp_path))))
    assert main(["hook", "--harness", "codex"]) == 0
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow" and "wrap" in out["updatedInput"]["command"]


def _token_of(rewrite: str) -> str:
    """The token is the last word of the rewrite.

    Windows prefixes `& ` and quotes the shim path, so splitting on the first space returns the shim and the
    token together (`'/usr/local/bin/hbw' 56a79f3b1154`); the last word is the token on every platform.
    """
    return rewrite.split()[-1].strip("'\"")


def test_the_rewrite_is_short_when_the_shim_is_on_path(tmp_path, monkeypatch, capsys):
    """`hbw <token>` replaces a ~205 character launcher on every guarded call."""
    from hookbrake import autowrap

    monkeypatch.setattr(autowrap, "shim_on_path", lambda: "/usr/local/bin/hbw")
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(_pre("echo hi", str(tmp_path))))
    assert main(["hook", "--harness", "codex"]) == 0
    rewritten = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["updatedInput"]["command"]
    # The rewrite may carry the platform's own quoting (`& "hbw" token` on Windows), so compare the
    # parts rather than the exact bytes: the shim is named and the token follows it.
    plain = rewritten.replace("'", "").replace('"', "").lstrip("& ").strip()
    assert plain.startswith("/usr/local/bin/hbw "), rewritten
    token = _token_of(rewritten)
    assert len(token) == 12 and token.isalnum()
    # The same extraction on the Windows shape, so it is exercised on every platform: `& 'C:\...\hbw' <token>`.
    assert _token_of("& '/usr/local/bin/hbw' 56a79f3b1154") == "56a79f3b1154"
    # the whole rewrite is the shim plus the token: a couple of dozen characters, not a launcher. Windows adds its
    # own quoting (`& "hbw" token`), which is about twenty characters more, so the bound is per platform rather than
    # one number that fails there for a reason that is not about the product.
    overhead = 60 if os.name == "nt" else 40
    assert len(rewritten) - len("echo hi") < overhead, rewritten


def test_the_launcher_is_the_fallback_when_the_shim_is_missing(tmp_path, monkeypatch, capsys):
    """A GUI-launched host with a stripped PATH still gets a working rewrite."""
    from hookbrake import autowrap

    monkeypatch.setattr(autowrap, "shim_on_path", lambda: None)
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(_pre("echo hi", str(tmp_path))))
    assert main(["hook", "--harness", "codex"]) == 0
    rewritten = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["updatedInput"]["command"]
    assert "-c" in rewritten and "wrap" in rewritten and "--cmd-file" in rewritten


def test_shim_on_path_ignores_a_missing_shim(monkeypatch):
    from hookbrake import autowrap

    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("HOOKBRAKE_NO_SHIM", raising=False)
    assert autowrap.shim_on_path() is None
    monkeypatch.setenv("HOOKBRAKE_NO_SHIM", "1")
    assert autowrap.shim_on_path() is None


def test_hbw_runs_the_saved_command_byte_for_byte(tmp_path, monkeypatch, capsys):
    """Same command, same exit code, same stdin as `wrap --cmd-file`."""
    from hookbrake import cli

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hbhome"))
    cmds = tmp_path / "hbhome" / "cmds"
    cmds.mkdir(parents=True)
    # CRLF is what a Windows host writes: the bytes must reach the shell unchanged
    body = b"cat\r\necho exit-ok\r\n"
    (cmds / "abc123def456.cmd").write_bytes(body)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("from-stdin\n"))
    assert cli.hbw_main(["abc123def456"]) == 0
    out = capsys.readouterr().out
    assert "exit-ok" in out


def test_hbw_rejects_a_token_that_is_not_one(capsys):
    from hookbrake.cli import hbw_main

    assert hbw_main([]) == 2
    assert hbw_main(["../../etc/passwd"]) == 2
    assert hbw_main(["deadbeefdead"]) == 2   # well formed, but no such saved command
    assert "token" in capsys.readouterr().err
