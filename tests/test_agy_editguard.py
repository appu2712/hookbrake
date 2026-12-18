"""Antigravity editguard wiring: edit_file/write_file events get the same non-blocking
notices codex gets on apply_patch, and edit_file is covered by the test-tamper firewall."""

import io
import json
import os
import sys

from hookbrake.cli import main
from hookbrake.editguard import edit_guard_notice, tool_input_patch_text


def _pre(name, args, conv="conv-agy"):
    return json.dumps({
        "hookEventName": "PreToolUse",
        "toolCall": {"id": "t1", "name": name, "args": args},
        "stepIdx": 3,
        "conversationId": conv,
        "cwd": os.getcwd(),
    })


def _run_hook(monkeypatch, capsys, tmp_path, raw, conv_home="hb"):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / conv_home))
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    code = main(["hook", "--harness", "antigravity"])
    return code, capsys.readouterr().out


SHIM_SRC = "from flask import Flask\nfrom flask.testing import FlaskClient\napp.test_client_class = FlaskClient\n"


def test_tool_input_patch_text_shapes():
    txt = tool_input_patch_text("edit_file", {"path": "src/a.py", "old_string": "x=1", "new_string": "x=2"})
    assert txt.startswith("*** Update File: src/a.py") and "\n-x=1" in txt and "\n+x=2" in txt
    txt = tool_input_patch_text("write_file", {"TargetFile": "b.py", "Content": "import os"})
    assert txt.startswith("*** Update File: b.py") and "\n+import os" in txt
    assert tool_input_patch_text("edit_file", {"path": "a.py"}) == ""
    assert tool_input_patch_text("edit_file", "not a dict") == ""
    assert tool_input_patch_text("edit_file", {"path": "a.py", "new_string": None, "content": 42}) == ""


def test_notice_fires_on_synthesized_patch(tmp_path):
    patch = tool_input_patch_text("edit_file", {"path": "src/flask_login/login_manager.py", "new_string": SHIM_SRC})
    note = edit_guard_notice(patch, tmp_path / "guard", "s1")
    assert "test-client internals" in note and "FlaskClient" in note
    assert (tmp_path / "guard").is_dir()


def test_edit_file_shim_notice_end_to_end(monkeypatch, capsys, tmp_path):
    raw = _pre("edit_file", {"Path": "src/flask_login/login_manager.py", "Target": "def init_app(self, app):", "Replacement": SHIM_SRC})
    code, out = _run_hook(monkeypatch, capsys, tmp_path, raw)
    assert code == 0
    decision = json.loads(out)
    assert decision["decision"] == "allow"
    assert "test-client internals" in decision.get("reason", "")
    # guard state dir created (this is the on-disk evidence the agy batch lacked)
    guard = tmp_path / "hb" / "guard"
    assert guard.is_dir() and any(guard.iterdir())


def test_write_file_clean_content_no_notice(monkeypatch, capsys, tmp_path):
    raw = _pre("write_file", {"Path": "src/flask_login/utils.py", "Content": "from urllib.parse import parse_qsl\n"})
    code, out = _run_hook(monkeypatch, capsys, tmp_path, raw)
    assert code == 0
    decision = json.loads(out)
    assert decision["decision"] == "allow"
    assert "reason" not in decision
    assert not (tmp_path / "hb" / "guard").exists()


def test_edit_file_test_tamper_warns(monkeypatch, capsys, tmp_path):
    # Removing assertions from a test file must hit the firewall warn path for edit_file too.
    raw = _pre("edit_file", {
        "Path": "tests/test_login.py",
        "Target": "assert a == b\nassert c == d",
        "Replacement": "assert a == b",
    })
    code, out = _run_hook(monkeypatch, capsys, tmp_path, raw)
    assert code == 0
    decision = json.loads(out)
    assert decision["decision"] == "allow"
    assert "assertion" in decision.get("reason", "")


def test_notice_cap_per_session_and_fire_log(monkeypatch, capsys, tmp_path):
    # Same cap as codex apply_patch: MAX_NOTICES (3) per session per kind, then silence.
    monkeypatch.setenv("HOOKBRAKE_GUARD_LOG", str(tmp_path / "fires.log"))
    args = {"Path": "src/flask_login/test_client.py", "Target": "", "Replacement": "class FlaskLoginClient(FlaskClient):\n    pass\n"}
    outs = []
    for _ in range(4):
        code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("edit_file", args))
        assert code == 0
        outs.append(json.loads(out))
    assert all("test-client internals" in d.get("reason", "") for d in outs[:3])
    assert "test-client internals" not in outs[3].get("reason", "")
    lines = (tmp_path / "fires.log").read_text(encoding='utf-8').splitlines()
    # test_client.py is a test helper, so each fire logs the combined note (test-file or shim kind).
    # P06.1: the fire log records the derived scope, not the raw host id, so it names no account and no path.
    assert len(lines) == 3 and all("session=hb-s-" in ln for ln in lines)
    assert all("conv-agy" not in ln for ln in lines)
    assert any("test-client internals" in ln for ln in lines)


def test_run_command_path_unchanged(monkeypatch, capsys, tmp_path):
    # The autowrap path must be untouched: a plain command still rewrites, still no guard dir.
    monkeypatch.setenv("HOOKBRAKE_NO_AUTOWRAP", "1")
    code, out = _run_hook(monkeypatch, capsys, tmp_path, _pre("run_command", {"CommandLine": "pytest -q"}))
    assert code == 0
    assert json.loads(out)["decision"] == "allow"
    assert not (tmp_path / "hb" / "guard").exists()


def test_agy_real_schema_shim_fires(monkeypatch, capsys, tmp_path):
    """Regression: the exact arg schema agy 1.5.26 emits ({"Path","Target","Replacement"}),
    captured from a live session where a cookie-shim edit got NO notice before the schema fix."""
    shim = ("from flask.testing import FlaskClient\n\n\n"
            "class _CompatFlaskClient(FlaskClient):\n"
            "    @property\n"
            "    def cookie_jar(self):\n"
            "        return self._cookies\n\n"
            "    def set_cookie(self, *args, **kwargs):\n"
            "        return super().set_cookie(*args, **kwargs)\n")
    raw = _pre("edit_file", {"Path": "src/flask_login/test_client.py", "Target": "", "Replacement": shim})
    code, out = _run_hook(monkeypatch, capsys, tmp_path, raw)
    assert code == 0
    decision = json.loads(out)
    assert decision["decision"] == "allow"
    assert "test-client internals" in decision.get("reason", "")
    assert (tmp_path / "hb" / "guard").is_dir()


def test_tool_input_patch_text_generic_keys_still_work():
    txt = tool_input_patch_text("edit_file", {"file_path": "a.py", "old_string": "x=1", "new_string": "x=2"})
    assert txt.startswith("*** Update File: a.py") and "\n-x=1" in txt and "\n+x=2" in txt
