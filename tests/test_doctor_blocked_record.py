"""The deny message sends the user to `hookbrake doctor`; that row has to have something to say.

The row read the action log, and action_log is off by default, so on a plain install it reported "none - no payload
has failed to parse since the log began" right after a payload had been denied. The one moment the safety net is
needed was the one moment it was empty. A blocked payload is now recorded in an always-on file that holds the host, a
count and a timestamp and no command content, and doctor reads that.
"""

import io
import json
import os
import sys
from pathlib import Path
from unittest import mock

from hookbrake import cli


def _run_hook(payload, hint="claude"):
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(payload.encode()), encoding="utf-8")
    with mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
        code = cli.main(["hook", "--harness", hint])
    return code, out.getvalue(), err.getvalue()


def _doctor_rows():
    out = io.StringIO()
    with mock.patch.object(sys, "stdout", out):
        assert cli.main(["doctor", "--json"]) == 0
    return {r["check"]: r for r in json.loads(out.getvalue())}


def _fresh_install(tmp_path, monkeypatch):
    home = tmp_path / "host-home"
    home.mkdir()
    state = tmp_path / "hb-state"          # no config written: action_log is off, as on a plain install
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    return home, state


def test_doctor_names_the_host_after_a_denied_unreadable_payload(tmp_path, monkeypatch):
    _, state = _fresh_install(tmp_path, monkeypatch)
    code, out, err = _run_hook("not json at all")
    assert code == 2 and "[hookbrake:unreadable-payload]" in out + err, "the payload must actually be denied"
    # The control, in the same fixture: a guard that denies everything would pass the assertion above and be useless.
    code_ok, out_ok, _ = _run_hook(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                               "session_id": "s", "tool_input": {"command": "ls -la"}}))
    assert code_ok == 0 and "unreadable-payload" not in out_ok, "a benign command must still be allowed"

    row = _doctor_rows()["unreadable hook payload"]
    assert row["status"] != "none", f"doctor saw nothing after a denied payload: {row}"
    assert "claude" in row["detail"], row
    assert (state / "blocked-unreadable.json").exists(), "the record must live in the state home the hook writes to"


def test_the_blocked_record_holds_no_command_text(tmp_path, monkeypatch):
    """It is always on, so it must never become a copy of what the agent ran."""
    _, state = _fresh_install(tmp_path, monkeypatch)
    secret = "rm -rf /sensitive/path"
    # Well formed, names a shell tool, carries no `command`: unjudgeable, so denied - and the payload text contains
    # a command that must not be copied into the always-on record.
    _run_hook(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s",
                          "tool_input": {"cmd": secret}}))
    raw = (state / "blocked-unreadable.json").read_text(encoding="utf-8")
    assert "sensitive" not in raw and "rm -rf" not in raw, f"the record copied the command: {raw}"
    record = json.loads(raw)
    assert record["claude"]["n"] == 1 and record["claude"]["last"]
