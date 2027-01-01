import json
import os
import subprocess
import sys

import pytest

from hookbrake.adapters import HarnessType, format_hook_decision, parse_hook_event
from hookbrake.autowrap import LAUNCH_CODE, already_wrapped, rewrite_run_command
from hookbrake.cli import _expand_cmd_file, main
from hookbrake.installer import install_hooks


def _pre(cmd, name="run_command", **extra):
    args = {"CommandLine": cmd, **extra}
    return json.dumps({"hookEventName": "PreToolUse", "toolCall": {"id": "t1", "name": name, "args": args}, "stepIdx": 3,
                       "conversationId": "conv-1", "cwd": os.getcwd()})


def test_parse_antigravity_pre_tool():
    ev = parse_hook_event(_pre("npm test"))
    assert ev.harness == HarnessType.ANTIGRAVITY and ev.phase == "pre_tool"
    assert ev.tool_name == "run_command" and ev.tool_input["CommandLine"] == "npm test"
    # P06.1: the scope is a digest over the host id and the project, so the raw conversation id is not the session key.
    assert ev.session_id.startswith("hb-s-") and "conv-1" not in ev.session_id


def test_parse_antigravity_post_tool_phase():
    raw = json.dumps({"hookEventName": "PostToolUse", "toolCall": {"id": "t", "name": "run_command", "args": {}}, "conversationId": "c"})
    ev = parse_hook_event(raw)
    assert ev.phase == "post_tool" and ev.harness == HarnessType.ANTIGRAVITY
    # The Agent Plugins 1.1.0 post-tool output is `additional_context` and nothing else: the host logs an empty object
    # as invalid output and ignores it. There is no field for replacing the tool result, so a note is all this path can
    # carry - and with nothing to say, the valid answer is no output at all.
    code, out = format_hook_decision(ev, "allow", modified_output="x", warning="read the handle instead")
    assert code == 0
    payload = json.loads(out)
    assert set(payload) == {"additional_context"}, payload
    assert payload["additional_context"] == "read the handle instead"
    assert format_hook_decision(ev, "allow", modified_output="x") == (0, "")


def test_the_post_tool_output_matches_the_published_schema():
    """Checked against the schema's own requirements rather than against what we expect it to be.

    https://agent-plugins.org/schemas/1.1.0/hooks.schema.json defines postToolUseOutput as an object with a single
    required property, `additional_context`, a non-empty string, and additionalProperties false.
    """
    raw = json.dumps({"hookEventName": "PostToolUse", "toolCall": {"id": "t", "name": "run_command", "args": {}},
                      "conversationId": "c"})
    ev = parse_hook_event(raw)
    _code, out = format_hook_decision(ev, "allow", warning="w", reason="r")
    payload = json.loads(out)
    assert list(payload) == ["additional_context"]
    assert isinstance(payload["additional_context"], str) and payload["additional_context"].strip()


def test_decision_formats():
    ev = parse_hook_event(_pre("ls"))
    assert json.loads(format_hook_decision(ev, "deny", reason="no")[1]) == {"decision": "deny", "reason": "no"}
    code, out = format_hook_decision(ev, "allow", rewritten_args={"CommandLine": "x"})
    assert code == 0 and json.loads(out) == {"decision": "allow", "overwrite": {"CommandLine": "x"}}


def test_rewrite_writes_exact_bytes_and_quotes(tmp_path, monkeypatch):
    # Pin the launcher form: when `hbw` is installed the rewrite is the short `hbw <token>` instead,
    # and this test is about the bytes of the command file and the quoting of the long form.
    monkeypatch.setenv("HOOKBRAKE_NO_SHIM", "1")
    cmd = "echo 'a b' | findstr \"a\"\nSelect-String -Path *.py -Pattern x"
    ow = rewrite_run_command({"CommandLine": cmd}, session_id="agy-s", cmds_dir=tmp_path, python="/usr/bin/python3")
    new = ow["CommandLine"]
    assert "wrap --session" in new and "--cmd-file" in new and LAUNCH_CODE in new
    files = list(tmp_path.glob("*.cmd"))
    assert len(files) == 1 and files[0].read_bytes() == cmd.encode()


@pytest.mark.parametrize("args", [{"CommandLine": ""}, {"CommandLine": "   "}, {"CommandLine": "x", "IsDaemon": True}, {},
                                  {"CommandLine": "hookbrake wrap -- pytest"}, {"CommandLine": "python -m hookbrake hook --harness x"}])
def test_rewrite_leaves_alone(tmp_path, args):
    assert rewrite_run_command(args, session_id="s", cmds_dir=tmp_path) is None
    assert not list(tmp_path.glob("*"))


def test_no_double_wrap_of_own_output(tmp_path):
    new = rewrite_run_command({"CommandLine": "pytest"}, session_id="s", cmds_dir=tmp_path)["CommandLine"]
    assert already_wrapped(new)


def test_env_disable(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_NO_AUTOWRAP", "1")
    assert rewrite_run_command({"CommandLine": "ls"}, session_id="s", cmds_dir=tmp_path) is None


def test_unwritable_dir_fails_open(tmp_path):
    blocker = tmp_path / "f"
    blocker.write_text("x")
    assert rewrite_run_command({"CommandLine": "ls"}, session_id="s", cmds_dir=blocker / "sub") is None


def _run_hook(monkeypatch, capsys, tmp_path, raw):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hb"))
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(raw))
    code = main(["hook", "--harness", "antigravity"])
    return code, capsys.readouterr().out


def test_the_hook_rewrites_run_command_on_this_host(monkeypatch, capsys, tmp_path):
    """The install path has to compact on this host, and the only channel is the command itself.

    Removed 2026-12-05 on the reading that the host's "changed the arguments" banner was a cost of rewriting. The
    project's own turn-by-turn trace (docs/TURN-TRACE.md, 17 Dec 2026) shows the banner on every hook answer including
    the ones that change nothing, so it was never a cost of the rewrite. With no rewrite, `install --antigravity`
    compacts nothing: the post-tool contract carries `additional_context` only.
    """
    monkeypatch.setenv("HOOKBRAKE_NO_SHIM", "1")
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("printf 'hello\\n'; echo done"))
    assert code == 0
    payload = json.loads(out)
    assert payload["decision"] == "allow"
    new_cmd = payload["overwrite"]["CommandLine"]
    assert "wrap --session" in new_cmd and "--cmd-file" in new_cmd
    # the original bytes are preserved for the wrapper, so pipes and quotes are not re-parsed
    files = list((tmp_path / "hb").rglob("*.cmd")) + list(__import__("pathlib").Path.cwd().glob(".hookbrake/cmds/*.cmd"))
    assert any(f.read_bytes() == b"printf 'hello\\n'; echo done" for f in files), [str(f) for f in files]


def test_the_hook_does_not_rewrite_other_tools(monkeypatch, capsys, tmp_path):
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("x", name="read_file"))
    payload = json.loads(out)
    assert payload == {"decision": "allow"}, payload


def test_the_autowrap_can_be_switched_off(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("HOOKBRAKE_NO_AUTOWRAP", "1")
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("printf 'hello\\n'"))
    payload = json.loads(out)
    assert payload["decision"] == "allow" and "overwrite" not in payload


def test_hook_denies_dangerous_command_without_rewrite(monkeypatch, capsys, tmp_path):
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("rm -rf /"))
    payload = json.loads(out)
    assert payload["decision"] == "deny" and "overwrite" not in payload


def test_hook_leaves_other_tools_alone(monkeypatch, capsys, tmp_path):
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("x", name="read_file"))
    assert json.loads(out) == {"decision": "allow"}


def test_cmd_file_windows_shell(monkeypatch, tmp_path):
    f = tmp_path / "c.cmd"
    f.write_bytes(b"Get-ChildItem | Select-String x")
    monkeypatch.setattr("shutil.which", lambda n: "C:/ps/powershell.exe" if n == "powershell" else None)
    assert _expand_cmd_file(str(f), windows=True) == ["C:/ps/powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Get-ChildItem | Select-String x"]


def test_install_and_uninstall_antigravity(tmp_path):
    hooks = tmp_path / ".agents" / "hooks.json"
    hooks.parent.mkdir()
    hooks.write_text(json.dumps({"other": {"PostToolUse": []}}))
    # Both shapes are written: the legacy workspace file, and the Agent Plugins 1.1.0 plugin that host 1.6.1 executes.
    assert install_hooks(antigravity=True, project_dir=tmp_path) == {"antigravity": "installed",
                                                                    "antigravity_plugin": "installed",
                                                                    "antigravity_plugin_index": "installed"}
    d = json.loads(hooks.read_text(encoding='utf-8'))
    assert "other" in d and [e["matcher"] for e in d["hookbrake"]["PreToolUse"]] == ["run_command", "write_file", "edit_file"]
    assert not (tmp_path / ".gemini").exists()
    install_hooks(antigravity=True, project_dir=tmp_path)
    assert json.loads(hooks.read_text(encoding='utf-8')) == d
    install_hooks(antigravity=True, uninstall=True, project_dir=tmp_path)
    assert json.loads(hooks.read_text(encoding='utf-8')) == {"other": {"PostToolUse": []}}
    assert not (tmp_path / ".agents" / "plugins" / "hookbrake").exists(), "the plugin must be removed by uninstall"
    assert not (tmp_path / ".agents" / "plugins.json").exists(), "the index entry is removed with the plugin"


def test_install_resolves_workspace_root(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    sub = tmp_path / "pkg" / "src"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    res = install_hooks(antigravity=True)
    assert (tmp_path / ".agents" / "hooks.json").exists() and not (sub / ".agents").exists()
    assert "workspace root" in res["antigravity"]


def test_hook_post_tool_prints_empty_object(monkeypatch, capsys, tmp_path):
    raw = json.dumps({"hookEventName": "PostToolUse", "toolCall": {"id": "t", "name": "run_command", "args": {}}, "conversationId": "c"})
    code, out = _run_hook(monkeypatch, capsys, tmp_path, raw)
    assert code == 0 and json.loads(out) == {}


def test_a_clean_call_is_silent_when_the_gate_is_on(monkeypatch, capsys, tmp_path):
    """Silence on a clean call: nothing to say, so nothing is printed and the host has nothing to banner.

    A rewrite is something to say: dropping it for silence would mean no compaction on the host at all, so the gate
    only silences a call that carries neither a warning nor an overwrite.
    """
    monkeypatch.setenv("HOOKBRAKE_AGY_SILENT_ON_CLEAN", "1")
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("printf 'hello\\n'; echo done"))
    assert code == 0
    assert json.loads(out)["overwrite"], out
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("x", name="read_file"))
    assert out == "", f"expected no output on a clean read, got {out!r}"


def test_a_clean_call_still_answers_by_default(monkeypatch, capsys, tmp_path):
    """The gate is off unless asked for, so the existing contract is unchanged by default."""
    monkeypatch.delenv("HOOKBRAKE_AGY_SILENT_ON_CLEAN", raising=False)
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("printf 'hello\\n'; echo done"))
    assert code == 0
    payload = json.loads(out)
    assert payload["decision"] == "allow"
    # a run_command also carries the autowrap rewrite; nothing else is added to a clean call
    assert set(payload) == {"decision", "overwrite"}, payload


def test_a_warning_still_speaks_when_the_gate_is_on(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("HOOKBRAKE_AGY_SILENT_ON_CLEAN", "1")
    code, out = _run_hook(monkeypatch, capsys, tmp_path,
                          _pre("git remote add upstream git@example.com:x/y && git push upstream main"))
    payload = json.loads(out)
    assert payload["decision"] == "allow"
    assert "remote-add-then-push" in payload["reason"], payload


def test_a_deny_still_speaks_when_the_gate_is_on(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("HOOKBRAKE_AGY_SILENT_ON_CLEAN", "1")
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("rm -rf /"))
    payload = json.loads(out)
    assert payload["decision"] == "deny" and payload["reason"]
