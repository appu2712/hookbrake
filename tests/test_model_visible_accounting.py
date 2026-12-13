"""Fifth directive, section 4: every model-visible surface is accounted, on the same evidence as the wrapper.

These are behavioural tests, not shape tests. Each one drives a real surface (the native hook path, an MCP tool
response, artifact retrieval) and then reads the recorded numbers back, so a surface that starts reporting a saving it
cannot support fails here rather than in a report.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import pytest

from hookbrake import artifacts, cli, mcp_server
from hookbrake.config import HookBrakeConfig


def _post(cmd, output, session="s4"):
    return {"hook_event_name": "PostToolUse", "session_id": session, "tool_name": "Bash", "tool_input": {"command": cmd},
            "tool_response": {"stdout": output, "exitCode": 1}, "cwd": "."}


def _run_hook(home, event):
    env = {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
            redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["hook"])
    return code, out.getvalue(), err.getvalue()


def _rows(home, event_type):
    with sqlite3.connect(str(home / "state.db")) as conn:
        return conn.execute(
            "SELECT chars_saved, gross_chars, overhead_chars, est_tokens_saved, provider_usage_tokens, reason"
            " FROM metrics WHERE event_type = ? ORDER BY id", (event_type,)).fetchall()


def _big_log() -> str:
    lines = [f"tests/test_mod.py::{i} FAILED" for i in range(300)]
    lines += ["E   assert 0 == 1" for _ in range(300)]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ native hook path

def test_the_hook_path_records_the_saving_the_model_actually_got(tmp_path):
    """The hook is a model-visible surface: its signed saving is input minus emitted payload minus its own notes."""
    log = _big_log()
    code, out, _err = _run_hook(tmp_path, _post("pytest -q", log))
    assert code == 0
    decision = json.loads(out)
    emitted_payload = decision.get("hookSpecificOutput", {}).get("updatedToolOutput") or ""
    rows = _rows(tmp_path, "hook_accounting")
    assert len(rows) == 1, rows
    saved, gross, overhead, est_tokens, provider_usage, reason = rows[0]
    assert gross == len(log)
    # The identity the row has to satisfy: what arrived, minus what the model sees, minus the notes charged on top.
    assert saved == gross - len(emitted_payload) - overhead
    assert overhead >= 0
    assert provider_usage is None, "the hook path sees no provider usage, so unknown must stay None"
    assert "basis=" in reason and "strategy=" in reason


def test_the_hook_path_never_claims_a_token_saving_it_did_not_measure(tmp_path):
    """A character saving is not a token measurement: the hook row records characters and leaves tokens unknown."""
    _run_hook(tmp_path, _post("pytest -q", _big_log()))
    saved, gross, overhead, est_tokens, provider_usage, reason = _rows(tmp_path, "hook_accounting")[0]
    assert est_tokens == 0, "no token measurement was taken on this path"
    assert provider_usage is None


def test_a_passthrough_hook_output_records_no_saving(tmp_path):
    """Nothing was compacted and nothing was redacted, so there is nothing to claim."""
    code, out, _err = _run_hook(tmp_path, _post("echo hi", "hi\n"))
    assert code == 0
    assert _rows(tmp_path, "hook_accounting") == []


# ------------------------------------------------------------------ MCP responses

def test_mcp_accounting_records_zero_while_the_payload_is_duplicated(tmp_path):
    cfg = HookBrakeConfig(home_dir=tmp_path, mcp_duplicate_payload=True)
    with mock.patch.object(mcp_server, "_duplicate_payload", lambda: True), \
            mock.patch("hookbrake.config.load_config", lambda *a, **k: cfg):
        mcp_server._text_result({"summary": "ok", "items": list(range(50))}, False, True)
    rows = _rows(tmp_path, "mcp_accounting")
    assert len(rows) == 1
    assert rows[0][0] == 0, "the duplicated form is the baseline, so it saves nothing"
    assert rows[0][4] is None


def test_mcp_accounting_records_the_dropped_copy_when_duplication_is_off(tmp_path):
    cfg = HookBrakeConfig(home_dir=tmp_path, mcp_duplicate_payload=False)
    payload = {"summary": "ok", "items": list(range(50))}
    with mock.patch.object(mcp_server, "_duplicate_payload", lambda: False), \
            mock.patch("hookbrake.config.load_config", lambda *a, **k: cfg):
        mcp_server._text_result(payload, False, True)
    saved, gross, overhead, est_tokens, provider_usage, reason = _rows(tmp_path, "mcp_accounting")[0]
    serialized = len(json.dumps(payload, ensure_ascii=False))
    assert gross == 2 * serialized
    assert saved == serialized - len("ok")
    assert overhead == len("ok"), "the short summary line is the only thing left on the wire"
    assert "duplicate_payload=false" in reason
    assert est_tokens >= 0


def test_mcp_accounting_never_changes_the_wire_result(tmp_path, monkeypatch):
    """Accounting is a side channel: a broken metrics store must not alter what a host receives."""
    def _boom(*a, **k):
        raise RuntimeError("store unavailable")

    with mock.patch.object(mcp_server, "_record_response_accounting", lambda *a, **k: _boom()):
        with pytest.raises(RuntimeError):
            mcp_server._text_result({"summary": "ok"}, False, True)
    # And the real function swallows its own failure rather than raising into the response path.
    with mock.patch("hookbrake.config.load_config", lambda *a, **k: _boom()):
        res = mcp_server._text_result({"summary": "ok"}, False, True)
    assert res["isError"] is False
    assert "structuredContent" in res


# ------------------------------------------------------------------ artifact retrieval integrity

def _seed_artifact(tmp_path, text, *, name="out.log"):
    store = tmp_path / "artifacts"
    store.mkdir(parents=True, exist_ok=True)
    path = store / name
    path.write_text(text, encoding="utf-8")
    artifacts.index_artifact(store, "hb-deadbeef", path, text, session_id="s4")
    return store, path


def test_retrieval_refuses_an_artifact_whose_bytes_changed(tmp_path):
    store, path = _seed_artifact(tmp_path, "line one\nline two\n")
    assert "line one" in artifacts.retrieve(store, "hb-deadbeef", mode="full")
    path.write_text("line one\nline two tampered\n", encoding="utf-8")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.retrieve(store, "hb-deadbeef", mode="full")


def test_retrieval_refuses_a_path_outside_the_artifact_store(tmp_path):
    """The recorded path is data. A row pointing at a file elsewhere is not served, whatever its hash says."""
    store = tmp_path / "artifacts"
    store.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("unintended file contents\n", encoding="utf-8")
    artifacts.index_artifact(store, "hb-outside", outside, outside.read_text(encoding="utf-8"), session_id="s4")
    with pytest.raises(artifacts.ArtifactError, match="outside the artifact store"):
        artifacts.retrieve(store, "hb-outside", mode="full")


def test_retrieval_refuses_a_symlink_leading_out_of_the_store(tmp_path):
    store = tmp_path / "artifacts"
    store.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("unintended file contents\n", encoding="utf-8")
    link = store / "link.log"
    link.symlink_to(outside)
    artifacts.index_artifact(store, "hb-link", link, outside.read_text(encoding="utf-8"), session_id="s4")
    with pytest.raises(artifacts.ArtifactError, match="outside the artifact store"):
        artifacts.retrieve(store, "hb-link", mode="full")


def test_an_unknown_handle_is_an_error_not_an_empty_view(tmp_path):
    store = tmp_path / "artifacts"
    with pytest.raises(artifacts.ArtifactError):
        artifacts.retrieve(store, "hb-nothere", mode="full")
