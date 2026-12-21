"""Doctor must look for HookBrake's state where the hook writes it.

The two state rows - "unreadable hook payload" and "installed but not judging" - were given `Path.home()`, which is
right for the host settings files and wrong for HookBrake's own state: the hook writes
~/.hookbrake/unmapped-payloads.json and ~/.hookbrake/actions.log, so doctor read ~/unmapped-payloads.json and
~/actions.log, found nothing, and reported "none" on every real install regardless of what the hook had recorded.

That is the defect this file exists for: a check that reports green because it is looking in an empty directory, in
the one command a user runs when something already feels wrong. The test writes the state where the hook writes it and
fails if doctor does not see it, so it fails on the build that had the bug.
"""

import io
import json
import os
import sys
from pathlib import Path
from unittest import mock

from hookbrake import cli


def _doctor_json(tmp_path, monkeypatch):
    home = tmp_path / "host-home"          # Path.home(): where host settings live
    state = tmp_path / "hb-state"          # HOOKBRAKE_HOME: where the hook writes its own files
    home.mkdir()
    state.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    out = io.StringIO()
    with mock.patch.object(sys, "stdout", out), mock.patch.object(Path, "home", return_value=home):
        assert cli.main(["doctor", "--json"]) == 0
    return json.loads(out.getvalue()), state


def _row(rows, name):
    return next(r for r in rows if r["check"] == name)


def test_doctor_finds_the_unmapped_payload_record_where_the_hook_writes_it(tmp_path, monkeypatch):
    rows, state = _doctor_json(tmp_path, monkeypatch)
    # The hook writes its marker into HOOKBRAKE_HOME; write it there, exactly as the hook does.
    (state / "unmapped-payloads.json").write_text(json.dumps({"claude|sess-1": "2026-12-21T17:00:00Z"}), encoding="utf-8")
    out = io.StringIO()
    with mock.patch.object(sys, "stdout", out), mock.patch.object(Path, "home", return_value=tmp_path / "host-home"):
        assert cli.main(["doctor", "--json"]) == 0
    rows = json.loads(out.getvalue())
    row = _row(rows, "installed but not judging")
    assert row["status"] != "none", f"doctor cannot see the state the hook wrote: {row}"
    assert "claude" in row["status"], row


def test_doctor_still_reads_host_settings_from_the_real_home(tmp_path, monkeypatch):
    """The fix must not move the host-settings rows: they belong under Path.home()."""
    home = tmp_path / "host-home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text('{"hooks": {"hookbrake": true}}', encoding="utf-8")
    state = tmp_path / "hb-state"
    state.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    out = io.StringIO()
    with mock.patch.object(sys, "stdout", out), mock.patch.object(Path, "home", return_value=home):
        assert cli.main(["doctor", "--json"]) == 0
    rows = json.loads(out.getvalue())
    assert _row(rows, "claude hook")["status"] == "hook entry present"
