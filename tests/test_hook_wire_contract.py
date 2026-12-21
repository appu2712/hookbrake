"""One gate row per host: the exact bytes we emit, the exit status, and whether that host reads it as a block.

Why this file exists. A guard can report a block and permit the command. The audit reads only what we emit, so the
question "does this host block on this output" has to be answered here, against each vendor's own rule, not against
our adapter's intent.

The readers below are written from the published contracts, not from our code:

  Claude Code  PreToolUse - exit 2 with a reason on stderr blocks; or exit 0 with
               hookSpecificOutput.permissionDecision "deny" + permissionDecisionReason.
  Codex CLI    PreToolUse - exit 2 WITH a reason on stderr blocks (exit 2 with an empty stderr is recorded as a
               failure and does NOT block); or exit 0 with hookSpecificOutput.permissionDecision "deny" +
               permissionDecisionReason. Source: learn.chatgpt.com/docs/hooks, PreToolUse; and
               codex-rs/hooks/src/events/pre_tool_use.rs, whose test permission_decision_deny_blocks_processing
               feeds exactly our payload and asserts the call is blocked.
  Gemini CLI   PreToolUse - a JSON decision on stdout: {"decision": "deny", "reason": ...}.
  Cursor       PreToolUse - a JSON permission on stdout: {"permission": "deny", "user_message": ...}.
  Antigravity  PreToolUse - a JSON decision on stdout: {"decision": "deny", "reason": ...}.
  generic      The Claude-shaped JSON decision, and exit 2 as the fallback.

Codex's own failure rule matters as much as its deny rule, and it is why the installed handler sets
onFailure: block (installer._upsert_codex): a hook that crashes, times out, or prints JSON the host cannot use is
recorded as FAILED, and a failed handler lets the tool run unless onFailure is block. The last test in this file
holds the invariant that makes that setting safe - we never emit permissionDecision "allow" without updatedInput,
which the host rejects as an unsupported decision (a failure, and therefore a block once onFailure is block).
"""

import json

import pytest

from hookbrake.adapters import HarnessType, HookEvent, format_hook_decision


def _ev(harness, phase="pre_tool"):
    return HookEvent(harness=harness, phase=phase, session_id="s", tool_name="Bash")


def _json(out):
    return json.loads(out) if out.strip() else {}


# --- each host's documented rule, expressed as a reader -------------------------------------------------------

def _reads_claude(code, out, err):
    if code == 2 and err.strip():
        return True
    return _json(out).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


def _reads_codex(code, out, err):
    if code == 2:
        return bool(err.strip())  # exit 2 with an empty stderr is a failure, not a block
    if code != 0:
        return False  # any other status is a failure; it blocks only under onFailure: block
    return _json(out).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


def _reads_json_decision(code, out, err):
    return _json(out).get("decision") == "deny"


def _reads_cursor(code, out, err):
    return _json(out).get("permission") == "deny"


def _reads_generic(code, out, err):
    return _reads_json_decision(code, out, err) or (code == 2 and bool(err.strip()))


READERS = {
    HarnessType.CLAUDE: _reads_claude,
    HarnessType.CODEX: _reads_codex,
    HarnessType.GEMINI: _reads_json_decision,
    HarnessType.CURSOR: _reads_cursor,
    HarnessType.ANTIGRAVITY: _reads_json_decision,
    HarnessType.GENERIC: _reads_generic,
}


# --- the pinned bytes ----------------------------------------------------------------------------------------

DENY_BYTES = {
    HarnessType.CLAUDE: (2, {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                    "permissionDecision": "deny",
                                                    "permissionDecisionReason": "no"}}),
    # Codex reads the JSON, not the status: this row is the one the audit flagged, and it is correct by contract.
    HarnessType.CODEX: (0, {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                   "permissionDecision": "deny",
                                                   "permissionDecisionReason": "no"}}),
    HarnessType.GEMINI: (2, {"decision": "deny", "reason": "no"}),
    HarnessType.CURSOR: (2, {"permission": "deny", "user_message": "no", "agent_message": "no"}),
    HarnessType.ANTIGRAVITY: (0, {"decision": "deny", "reason": "no"}),
    HarnessType.GENERIC: (2, {"decision": "deny", "reason": "no"}),
}


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
def test_deny_bytes_and_status_are_pinned_and_the_host_reads_a_block(harness):
    want_code, want_payload = DENY_BYTES[harness]
    code, out = format_hook_decision(_ev(harness), "deny", reason="no")
    assert (code, _json(out)) == (want_code, want_payload), f"{harness.value}: deny bytes moved"
    # The host's own reader, not our intent, decides whether the command is stopped.
    assert READERS[harness](code, out, "no\n") is True, (
        f"{harness.value}: we emit a deny the host does not read as one - the guard would permit the command")


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
def test_allow_does_not_block(harness):
    code, out = format_hook_decision(_ev(harness), "allow")
    assert code == 0, f"{harness.value}: a clean allow must exit 0"
    assert READERS[harness](code, out, "") is False


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
def test_a_warning_never_blocks(harness):
    code, out = format_hook_decision(_ev(harness), "allow", warning="careful")
    assert READERS[harness](code, out, "") is False, f"{harness.value}: a warning must never stop the command"


def test_codex_deny_carries_the_documented_fields_and_nothing_invented():
    """The deny fields are the host's own wire struct (PreToolUseHookSpecificOutputWire), not a shape we made up."""
    code, out = format_hook_decision(_ev(HarnessType.CODEX), "deny", reason="no")
    body = _json(out)
    assert code == 0
    assert set(body) == {"hookSpecificOutput"}
    assert set(body["hookSpecificOutput"]) == {"hookEventName", "permissionDecision", "permissionDecisionReason"}
    assert body["hookSpecificOutput"]["hookEventName"] == "PreToolUse"


def test_codex_rewrite_is_allow_plus_a_string_command():
    """Codex rewrites only through permissionDecision: allow with updatedInput.command as a string."""
    code, out = format_hook_decision(_ev(HarnessType.CODEX), "allow", rewritten_args={"command": "echo x"})
    body = _json(out)["hookSpecificOutput"]
    assert code == 0
    assert body["permissionDecision"] == "allow"
    assert isinstance(body["updatedInput"]["command"], str)


def test_codex_never_sends_an_allow_decision_without_updated_input():
    """The invariant behind onFailure: block, on the one host where it matters.

    Codex records permissionDecision "allow" with no updatedInput as an unsupported decision - a FAILED handler
    (codex-rs test permission_decision_allow_without_updated_input_fails_open). With onFailure: block a failed
    handler stops the tool, so emitting that shape would turn a benign call into a false denial. Codex is the only
    host that both reads "allow" and has the setting, so the row is scoped to it: Claude's warn path legitimately
    sends permissionDecision "allow" with additionalContext, and no setting of ours turns that into a failure.
    """
    for kwargs in ({}, {"warning": "careful"}, {"rewritten_args": None}):
        code, out = format_hook_decision(_ev(HarnessType.CODEX), "allow", **kwargs)
        sent = _json(out).get("hookSpecificOutput", {})
        assert sent.get("permissionDecision") != "allow", "allow decision without updatedInput would be a failure"


def test_codex_installed_handler_is_sync_and_fails_closed():
    """A crashed, timed-out or unparseable hook must deny, not permit.

    Codex defaults onFailure to continue: a failed PreToolUse handler lets the tool run. Only a synchronous handler
    can apply control effects at all, so async: true would make the deny path inert as well.
    """
    import tempfile
    from pathlib import Path

    from hookbrake.installer import install_hooks

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        install_hooks(codex=True, project_dir=root)
        data = json.loads((root / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    handlers = [h for e in data["hooks"]["PreToolUse"] for h in e["hooks"]]
    ours = [h for h in handlers if "hook --harness codex" in h["command"]]
    assert ours, "the Codex hook was not installed"
    for h in ours:
        assert h.get("onFailure") == "block", "a failed Codex hook would let the command run"
        assert not h.get("async"), "an async handler cannot block on Codex at all"


# --- an unreadable payload must deny, on every host, through one path -----------------------------------------

# Malformed: nothing parseable, or JSON that is not an object. Denies, on every host. It is rare, it is not a
# host's normal shape, and a truncated payload can hide a command, so guessing here is the dangerous option.
MALFORMED = [
    "not json at all",
    '{"hook_event_name": "PreToolUse", "tool_input": ',      # truncated
    '[]',                                                     # valid JSON, wrong shape
]

# Well formed, but a shape we do not map. This is systematic - every call from that host - so it warns and allows
# rather than denying: a blanket deny is an outage, and an outage ends with the guard uninstalled.
UNMAPPED = [
    '{"type": "totally-new-event", "payload": {"x": 1}}',
    '{"something": "we have never seen", "session_id": "u1"}',
]


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
@pytest.mark.parametrize("payload", MALFORMED)
def test_unreadable_payload_denies_on_every_host(harness, payload, tmp_path, monkeypatch):
    """Fail-closed ruling: a payload the guard cannot read is a deny, and the reason says how to recover.

    The host's own reader decides, so a host that reads only JSON and a host that reads only the status are both
    covered by the same row.
    """
    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(payload))
    err = __import__("io").StringIO()
    monkeypatch.setattr("sys.stderr", err)
    out = __import__("io").StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", harness.value])
    stdout, stderr = out.getvalue(), err.getvalue()
    assert READERS[harness](code, stdout, stderr) is True, (
        f"{harness.value}: an unreadable payload was permitted (code={code}, out={stdout!r})")
    reason = stdout + stderr
    assert "[hookbrake:unreadable-payload]" in reason
    assert f"hookbrake doctor" in reason
    assert f"hookbrake disable --host {harness.value}" in reason


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
@pytest.mark.parametrize("payload", UNMAPPED)
def test_unmapped_payload_warns_and_allows(harness, payload, tmp_path, monkeypatch):
    """A shape we do not map must not be an outage: it runs, and the warning says the call was not checked.

    One warning per session, because a warning on every call is a warning nobody reads, and the doctor line and
    the action log are the places a person looks when something feels wrong.
    """
    import io

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", harness.value])
    stdout = out.getvalue()
    assert READERS[harness](code, stdout, "") is False, (
        f"{harness.value}: an unmapped payload was blocked (code={code}, out={stdout!r}) - that is the outage")
    assert "[hookbrake:unmapped-payload]" in stdout
    assert "hookbrake doctor" in stdout

    # The second call in the same session is silent, and still allowed.
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    out2 = io.StringIO()
    monkeypatch.setattr("sys.stdout", out2)
    assert main(["hook", "--harness", harness.value]) == 0
    assert "[hookbrake:unmapped-payload]" not in out2.getvalue()

    # The doctor sees it, which is the line a user actually runs when something feels wrong.
    from hookbrake.cli import unmapped_payload_hosts

    assert harness.value in unmapped_payload_hosts(tmp_path)


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
def test_a_shell_tool_with_no_command_denies(harness, tmp_path, monkeypatch):
    """Well formed, names a shell tool, carries no command: a shell call with nothing to run, not an unknown shape."""
    import io

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.StringIO(
        '{"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s", "tool_input": {}}'))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", harness.value])
    assert READERS[harness](code, out.getvalue(), "") is True
    assert "[hookbrake:unreadable-payload]" in out.getvalue()


def test_host_names_matches_the_harness_enum():
    """The host list the CLI offers and the enum the adapters know must be the same list.

    grok was in the enum and in the installer but missing from HOST_NAMES, so `hookbrake disable --host grok` - the
    escape the deny message tells the user to run - was rejected by the argument parser.
    """
    from hookbrake.adapters import HarnessType
    from hookbrake.cli import HOST_NAMES

    assert HOST_NAMES == tuple(h.value for h in HarnessType)


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
def test_a_readable_clean_payload_still_allows(harness, tmp_path, monkeypatch):
    """The fail-closed path must not swallow the normal case: the same entry point still allows."""
    import io

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    payload = dict(CLEAN_PAYLOADS.get(harness, {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                                "tool_input": {"command": "ls"}}))
    payload.update({"session_id": "s", "cwd": str(tmp_path)})
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", harness.value])
    assert READERS[harness](code, out.getvalue(), "") is False


def test_disable_host_is_the_documented_escape_and_is_user_run(tmp_path, monkeypatch, capsys):
    """The escape is a command the user runs, which writes global config; it is not an env var a model can set."""
    import io

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    assert main(["disable", "--host", "codex"]) == 0
    assert "OFF for codex" in capsys.readouterr().out
    # With the guard off for codex, an unreadable payload is no longer a deny there...
    monkeypatch.setattr("sys.stdin", io.StringIO("not json at all"))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    assert main(["hook", "--harness", "codex"]) == 0 and not out.getvalue()
    # ...and every other host is untouched.
    monkeypatch.setattr("sys.stdin", io.StringIO("not json at all"))
    assert main(["hook", "--harness", "claude"]) == 2
    assert main(["enable", "--host", "codex"]) == 0
    assert "ON again for codex" in out.getvalue()


# --- "can I see something to judge", not "did parsing succeed" ------------------------------------------------

NOT_JUDGEABLE = [
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash"}, "no tool_input at all"),
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": "rm -rf /"}, "tool_input is a string"),
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": ""}}, "empty command"),
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {}}, "no command key"),
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": 7}}, "command is not a string"),
]


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
@pytest.mark.parametrize("payload,why", NOT_JUDGEABLE, ids=[w for _, w in NOT_JUDGEABLE])
def test_a_payload_with_nothing_to_judge_denies(harness, payload, why, tmp_path, monkeypatch):
    """A host that renames or drops `command` would otherwise pass every shell call unchecked.

    The criterion is not "did parsing succeed" but "can I see something to judge": a tool name we know, a
    tool_input that is an object, and, for a shell tool, a non-empty command string.
    """
    import io

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    err = io.StringIO()
    monkeypatch.setattr("sys.stderr", err)
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", harness.value])
    assert READERS[harness](code, out.getvalue(), err.getvalue()) is True, f"{harness.value}: {why} was permitted"
    assert "[hookbrake:unreadable-payload]" in (out.getvalue() + err.getvalue())


CLEAN_PAYLOADS = {
    # Each host's own shell tool name: a payload in another host's shape is a shape change, and the point of this
    # test is the normal case, not whether we guess a host's vocabulary.
    HarnessType.ANTIGRAVITY: {"hook_event_name": "PreToolUse",
                              "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}},
}


@pytest.mark.parametrize("harness", sorted(READERS, key=lambda h: h.value))
def test_a_normal_shell_call_is_not_denied_on_any_host(harness, tmp_path, monkeypatch):
    import io

    from hookbrake.cli import main

    payload = CLEAN_PAYLOADS.get(harness, {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                           "tool_input": {"command": "ls"}})
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", harness.value])
    assert code == 0, f"{harness.value}: denied a normal shell call"
    assert "[hookbrake:unreadable-payload]" not in out.getvalue()


@pytest.mark.parametrize("payload,why", [
    ({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "/tmp/x"}}, "a non-shell tool with arguments"),
])
def test_a_judgeable_payload_is_not_denied(payload, why, tmp_path, monkeypatch):
    import io

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", "claude"])
    assert code == 0, f"{why}: denied a payload we can judge"
    assert "[hookbrake:unreadable-payload]" not in out.getvalue()


def test_the_unmapped_warning_comes_back_every_fifty_calls(tmp_path, monkeypatch):
    """Once per session is not enough for a session that runs all day: the first warning scrolls away."""
    import io

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    payload = '{"something": "we have never seen", "session_id": "long-session"}'
    warned_at = []
    for call in range(1, 52):
        monkeypatch.setattr("sys.stdin", io.StringIO(payload))
        monkeypatch.setattr("sys.stderr", io.StringIO())
        out = io.StringIO()
        monkeypatch.setattr("sys.stdout", out)
        assert main(["hook", "--harness", "claude"]) == 0
        if "[hookbrake:unmapped-payload]" in out.getvalue():
            warned_at.append(call)
    assert warned_at == [1, 51], f"the warning came back at {warned_at}, expected the first call and the fifty-first"


def test_a_0_5_6_marker_is_read_not_discarded(tmp_path, monkeypatch):
    """0.5.6 wrote a bare timestamp. Upgrading must not make the next call look like the first one."""
    import io
    import json

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    (tmp_path / "unmapped-payloads.json").write_text(json.dumps({"claude|old": "2026-12-21T17:00:00Z"}))
    monkeypatch.setattr("sys.stdin", io.StringIO('{"something": "new", "session_id": "old"}'))
    monkeypatch.setattr("sys.stderr", io.StringIO())
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    assert main(["hook", "--harness", "claude"]) == 0
    assert "[hookbrake:unmapped-payload]" not in out.getvalue(), "a 0.5.6 marker was ignored and the user warned twice"
    stored = json.loads((tmp_path / "unmapped-payloads.json").read_text())
    assert isinstance(stored["claude|old"], dict) and stored["claude|old"]["n"] == 2
