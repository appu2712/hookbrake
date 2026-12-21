"""A crash inside the guard is a deny, on every host, whatever the payload is spelled like.

`_fail_closed` decided the phase with `"PreToolUse" in raw`, which is Claude's spelling. Gemini sends BeforeTool,
Cursor beforeShellExecution, Codex no event name at all - so with the phase unset every host but Claude took the
non-blocking branch and returned 0, an allow. The docstring above the function says the opposite.
"""

import json

import pytest

from hookbrake import cli


PRE_TOOL = {
    "claude": {"hook_event_name": "PreToolUse", "session_id": "s", "tool_name": "Bash", "tool_input": {"command": "ls"}},
    "gemini": {"hook_event_name": "BeforeTool", "tool_name": "run_shell_command", "tool_input": {"command": "ls"}},
    "cursor": {"hook_event_name": "beforeShellExecution", "command": "ls"},
    "codex": {"tool_name": "Bash", "tool_input": {"command": "ls"}},
    "antigravity": {"toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}},
    "grok": {"hook_event_name": "beforeShellExecution", "command": "ls"},
}


@pytest.fixture(autouse=True)
def _no_phase(monkeypatch):
    """The crash happens before the phase is recorded, which is the whole point."""
    monkeypatch.setattr(cli, "_LAST_PHASE", {})


def _fail(harness, payload):
    import argparse

    args = argparse.Namespace(harness=harness)
    return cli._fail_closed(args, json.dumps(payload), RuntimeError("boom"))


@pytest.mark.parametrize("harness", sorted(PRE_TOOL))
def test_a_crash_before_the_phase_is_known_denies_on_every_host(harness, capsys):
    code = _fail(harness, PRE_TOOL[harness])
    out = capsys.readouterr().out
    assert code == 2, f"{harness}: a crash with the phase unset was an allow"
    assert "internal-error" in out


@pytest.mark.parametrize("harness", sorted(PRE_TOOL))
def test_a_post_tool_payload_passes_through(harness, capsys):
    """The other direction: a post-tool call cannot block anything, so it must not deny."""
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {"stdout": "x", "exitCode": 0}}
    assert _fail(harness, payload) == 0


def test_a_payload_that_cannot_be_parsed_denies(capsys):
    import argparse

    assert cli._fail_closed(argparse.Namespace(harness="claude"), "not json at all", RuntimeError("boom")) == 2
