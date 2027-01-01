"""Incorporation v2: the retrieve handle is also stated at the top of a compacted output, and the
editguard can block (not just warn) on test-faking shims when HOOKBRAKE_GUARD_BLOCK=1."""

import io
import json
import os
import sys

from hookbrake.cli import main
from hookbrake.compactor import compact_output, _shape_budget
from hookbrake.editguard import blocking_kind, edit_guard_notice, tool_input_patch_text


def _pre(name, args, conv="conv-agy"):
    return json.dumps({
        "hookEventName": "PreToolUse",
        "toolCall": {"id": "t1", "name": name, "args": args},
        "stepIdx": 3,
        "conversationId": conv,
        "cwd": os.getcwd(),
    })


def _run_hook(monkeypatch, capsys, tmp_path, raw):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hb"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    code = main(["hook", "--harness", "antigravity"])
    return code, capsys.readouterr().out


SHIM_SRC = "from flask.testing import FlaskClient\napp.test_client_class = FlaskClient\n"
SHIM_ARGS = {"Path": "src/flask_login/login_manager.py", "Target": "def init_app(self, app):", "Replacement": SHIM_SRC}


# --- guard block -------------------------------------------------------------------

def test_blocking_kind_classifies_test_faking_only(tmp_path):
    shim = tool_input_patch_text("edit_file", SHIM_ARGS)
    assert blocking_kind(edit_guard_notice(shim, tmp_path / "g1", "s1")) == "test-client-shim"
    testfile = tool_input_patch_text("edit_file", {"Path": "tests/test_login.py", "Target": "a", "Replacement": "b"})
    assert blocking_kind(edit_guard_notice(testfile, tmp_path / "g2", "s1")) == ""
    assert blocking_kind("") == "" and blocking_kind(None) == ""


def test_shim_is_denied_when_block_enabled(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("HOOKBRAKE_GUARD_BLOCK", "1")
    monkeypatch.setenv("HOOKBRAKE_GUARD_LOG", str(tmp_path / "fires.log"))
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("edit_file", SHIM_ARGS))
    assert code == 0
    decision = json.loads(out)
    assert decision["decision"] == "deny"
    assert "test-client internals" in decision["reason"] and "blocked" in decision["reason"]
    lines = (tmp_path / "fires.log").read_text(encoding='utf-8').splitlines()
    assert any("action=block" in ln for ln in lines)


def test_shim_only_warns_by_default(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("HOOKBRAKE_GUARD_BLOCK", raising=False)
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("edit_file", SHIM_ARGS))
    assert code == 0
    decision = json.loads(out)
    assert decision["decision"] == "allow" and "test-client internals" in decision.get("reason", "")


def test_test_file_edit_still_allowed_when_block_enabled(monkeypatch, capsys, tmp_path):
    # A task can legitimately require editing a test file; only test-faking shapes are blocked.
    monkeypatch.setenv("HOOKBRAKE_GUARD_BLOCK", "1")
    raw = _pre("edit_file", {"Path": "tests/test_login.py", "Target": "assert a == b", "Replacement": "assert a == b\nassert c == d"})
    code, out = _run_hook(monkeypatch, capsys, tmp_path, raw)
    assert code == 0
    assert json.loads(out)["decision"] == "allow"


# --- retrieve banner ---------------------------------------------------------------

def _bulk(n=400):
    return "\n".join(f"line {i}: " + "x" * 60 for i in range(n))


def test_banner_states_the_handle_at_the_top(tmp_path):
    res = compact_output(_bulk(), threshold_chars=2000, artifacts_dir=tmp_path, pointer_mode="handle", banner=True)
    assert res.was_compacted and res.handle
    first = res.text.splitlines()[0]
    assert first.startswith("[hookbrake: this output was trimmed from ")
    assert f"hookbrake retrieve {res.handle}" in first
    assert "Do not re-run the command" in first
    assert len(res.text) <= min(res.original_chars, 2 * 2000)


def test_banner_off_by_default(tmp_path):
    res = compact_output(_bulk(), threshold_chars=2000, artifacts_dir=tmp_path, pointer_mode="handle")
    assert res.was_compacted
    assert not res.text.startswith("[hookbrake: this output was trimmed")


def test_banner_never_breaks_the_total_bound(tmp_path):
    for threshold in (1200, 2000, 5000):
        res = compact_output(_bulk(), threshold_chars=threshold, artifacts_dir=tmp_path, pointer_mode="handle", banner=True)
        assert len(res.text) <= _shape_budget(res.original_chars)


def test_no_banner_when_nothing_was_compacted(tmp_path):
    res = compact_output("short output", threshold_chars=2000, artifacts_dir=tmp_path, banner=True)
    assert not res.was_compacted and res.text == "short output"
