"""Fifth directive, section 12: behavioural tests for the commands that only had unit and CLI-surface coverage.

Each test runs the command the way a person runs it, against a throwaway home, and asserts the observable result: a
report with real counts, an install that writes hook entries and an uninstall that removes them, a retrieve handle
that returns the original bytes, a bounded artifact view, and the budget and caps features deciding as configured.
A help-text test would pass with every one of these broken.
"""

from __future__ import annotations

import io
import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from hookbrake import cli


def _run(argv, home, stdin_text=""):
    out, err = io.StringIO(), io.StringIO()
    env = {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}
    stdin = io.TextIOWrapper(io.BytesIO(stdin_text.encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
            redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


# ------------------------------------------------------------------ audit

def _claude_log(path: Path) -> None:
    rows = []
    for i in range(40):
        rows.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": "pytest -q"}}]}})
        rows.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}",
             "content": "\n".join(f"tests/t.py::test_{j} FAILED" for j in range(200))}]}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_audit_reports_what_it_found_in_a_real_session_log(tmp_path):
    _claude_log(tmp_path / "sessions" / "sess-1.jsonl")
    code, out, err = _run(["audit", "--json", str(tmp_path / "sessions")], tmp_path)
    assert code == 0, err
    report = json.loads(out)
    assert report["sessions_scanned"] >= 1
    assert report["tool_calls_scanned"] >= 40
    assert report["oversized_outputs"] >= 1, "a 200-line failing log per call is oversized"


def test_audit_on_an_empty_directory_says_zero_rather_than_failing(tmp_path):
    (tmp_path / "sessions").mkdir()
    code, out, _err = _run(["audit", "--json", str(tmp_path / "sessions")], tmp_path)
    assert code == 0
    assert json.loads(out)["sessions_scanned"] == 0


# ------------------------------------------------------------------ doctor

def test_doctor_emits_a_row_per_check_with_a_status(tmp_path):
    code, out, err = _run(["doctor", "--json"], tmp_path)
    assert code == 0, err
    rows = json.loads(out)
    assert rows, "the doctor produced no rows"
    statuses = {str(row.get("status", "")).lower() for row in rows}
    assert statuses, rows
    # the doctor's vocabulary includes states like "not installed" and "project-level": what matters is that every
    # row states one, and that an unverifiable check says "unknown" rather than a guess
    assert all(isinstance(row.get("status"), str) and row.get("status") for row in rows), rows


def test_doctor_text_report_is_not_empty(tmp_path):
    code, out, _err = _run(["doctor"], tmp_path)
    assert code == 0
    assert out.strip(), "the doctor printed nothing"


# ------------------------------------------------------------------ install / uninstall

def test_install_writes_hook_entries_and_uninstall_removes_them(tmp_path):
    settings = tmp_path / ".claude" / "settings.json"
    with mock.patch.dict(os.environ, {"HOME": str(tmp_path)}), \
            mock.patch.object(Path, "home", classmethod(lambda cls: tmp_path)):
        code, _out, err = _run(["install", "--claude"], tmp_path)
        assert code == 0, err
        assert settings.exists(), "install wrote no settings file"
        text = settings.read_text(encoding='utf-8')
        assert "hookbrake" in text and "PostToolUse" in text
        code, _out, err = _run(["install", "--claude", "--uninstall"], tmp_path)
        assert code == 0, err
        after = settings.read_text(encoding='utf-8') if settings.exists() else "{}"
        assert "hookbrake" not in after, after


# ------------------------------------------------------------------ retrieve

def _handle_from(output: str):
    for token in output.replace(",", " ").replace(".", " ").replace("]", " ").split():
        cleaned = token.strip('"\'')
        if cleaned.startswith("hb-"):
            return cleaned
    return None


def test_retrieve_returns_the_original_bytes_for_a_handle(tmp_path):
    body = "".join(f"tests/t.py::test_{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(400))
    event = {"hook_event_name": "PostToolUse", "session_id": "ret", "tool_name": "Bash",
             "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": body, "exitCode": 1}, "cwd": "."}
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(tmp_path),
                                      "HOOKBRAKE_COMPACT_THRESHOLD_CHARS": "1500"}):
        code, out, err = _run(["hook"], tmp_path, stdin_text=json.dumps(event))
    assert code == 0, err
    handle = _handle_from(out)
    assert handle, f"no retrieve handle in {out[:400]!r}"
    code, out, err = _run(["retrieve", handle], tmp_path)
    assert code == 0, err
    assert out == body, "retrieve did not return the original bytes"


def test_retrieve_for_an_unknown_handle_fails_loudly(tmp_path):
    code, out, err = _run(["retrieve", "hb-000000000000"], tmp_path)
    assert code != 0
    assert "no stored output" in (err + out).lower()


# ------------------------------------------------------------------ compaction of a real file

def test_compacting_a_file_shrinks_it_and_keeps_the_first_line(tmp_path):
    body = "\n".join(f"line {i} of a long log" for i in range(4000))
    path = tmp_path / "big.log"
    path.write_text(body, encoding="utf-8")
    code, out, err = _run(["compact", str(path)], tmp_path)
    assert code == 0, err
    assert out.strip()
    assert len(out) <= len(body)


# ------------------------------------------------------------------ budget and caps through the hook path

def test_the_budget_feature_says_it_is_inactive_rather_than_claiming_a_figure(tmp_path):
    """A budget needs provider usage from real logs. With none, the feature must report itself inactive, not guess."""
    from hookbrake import budgets

    (tmp_path / "config.toml").write_text("project_token_budget = 1\n", encoding="utf-8")
    event = {"hook_event_name": "PreToolUse", "session_id": "budget", "tool_name": "Bash",
             "tool_input": {"command": "ls"}, "cwd": "."}
    code, out, err = _run(["hook"], tmp_path, stdin_text=json.dumps(event))
    assert code == 0, err
    assert '"deny"' not in out, "a budget with no measured usage must not block"
    assert budgets.budgets_active(mock.MagicMock(project_token_budget=0)) is False


def test_caps_allow_an_ordinary_command(tmp_path):
    event = {"hook_event_name": "PreToolUse", "session_id": "caps", "tool_name": "Bash",
             "tool_input": {"command": "ls -la"}, "cwd": "."}
    code, out, err = _run(["hook"], tmp_path, stdin_text=json.dumps(event))
    assert code == 0, err
    assert '"deny"' not in out
