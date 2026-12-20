"""P01: the decision record carries the directive's 5.3 field set, and unknown is null rather than zero."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import decision  # noqa: E402


def test_the_dataclass_and_the_schema_list_are_the_same_set():
    fields = set(decision.FIELDS)
    from dataclasses import fields as dc_fields

    assert fields == {f.name for f in dc_fields(decision.DecisionRecord)}


def test_every_field_is_present_in_every_record():
    rec = decision.DecisionRecord()
    data = rec.to_dict()
    for name in decision.FIELDS:
        assert name in data, f"{name} missing from the record"
    assert data["schema_version"] == decision.SCHEMA_VERSION


def test_unknown_is_null_and_never_zero():
    rec = decision.DecisionRecord()
    data = rec.to_dict()
    for name in ("baseline_local_tokens", "signed_local_delta", "provider_usage_reference"):
        assert data[name] is None, f"{name} invented a value"
    assert "baseline_local_tokens" in data["unknown_fields"]


def test_a_hook_record_accounts_for_what_the_model_sees():
    base = "x" * 1000
    selected = "x" * 400
    rec = decision.for_hook(host="claude", mode="hook", baseline=base, selected=selected, notes="note",
                            security_action="none", secrets=0, action="replace", channel="updatedToolOutput",
                            delivery="documented", strategy="log_dedup", basis="artifact-recoverable",
                            artifact_id="hb-abc", duration_ms=12.5, session="s1")
    data = rec.to_dict()
    assert data["signed_net_bytes"] == 1000 - 400 - len("note")
    assert data["actual_action"] == "replace"
    assert data["capability_contract_id"] == "claude:post_tool:updatedToolOutput"
    assert data["token_count_basis"] == "characters-only"
    assert data["baseline_local_tokens"] is None, "a character count must not be written as a token count"
    assert data["provider_usage_reference"] is None


def test_a_passthrough_record_does_not_claim_a_saving():
    base = "x" * 1000
    rec = decision.for_hook(host="gemini", mode="hook", baseline=base, selected=None, notes="", security_action="none",
                            secrets=0, action="passthrough", channel="", delivery="documented-deny",
                            strategy="log_dedup", basis="passthrough", artifact_id=None, duration_ms=None,
                            session="s1")
    data = rec.to_dict()
    assert data["signed_net_bytes"] == 0
    assert "no replacement channel" in data["decline_reason"]


def test_the_hook_path_writes_one_record_per_decision(tmp_path):
    import io
    import os
    from unittest import mock

    from hookbrake import cli

    body = "".join(f"tests/t.py::test_{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(500))
    event = {"hook_event_name": "PostToolUse", "session_id": "rec", "tool_name": "Bash",
             "tool_input": {"command": "pytest -q"}, "tool_response": {"stdout": body, "exitCode": 1}, "cwd": "."}
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(tmp_path), "HOOKBRAKE_DISABLE": ""}), \
            mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", out), \
            mock.patch.object(sys, "stderr", err):
        assert cli.main(["hook", "--harness", "claude"]) == 0, err.getvalue()
    with sqlite3.connect(tmp_path / "state.db") as conn:
        rows = conn.execute("SELECT reason FROM metrics WHERE event_type='decision_record'").fetchall()
    assert len(rows) == 1, f"expected one decision record, found {len(rows)}"
    data = json.loads(rows[0][0])
    assert data["host"] == "claude"
    assert data["actual_action"] == "replace"
    assert data["signed_net_bytes"] > 0
    assert data["unknown_fields"], "a hook record cannot know everything; it must say so"


def test_the_wrapper_writes_the_same_schema(tmp_path):
    """The record is one shape: the wrapper's sites write DecisionRecord too, with the wrapper named as the host."""
    import io
    import os
    import sqlite3
    import sys as _sys
    from contextlib import redirect_stderr, redirect_stdout
    from unittest import mock

    from hookbrake.config import HookBrakeConfig
    from hookbrake.wrapper import run_wrapped_command

    body = "".join(f"tests/t.py::test_{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(600))
    script = tmp_path / "emit.py"
    script.write_text(f"import sys; sys.stdout.write({body!r})", encoding="utf-8")
    cfg = HookBrakeConfig(home_dir=tmp_path)
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold", "HOOKBRAKE_DISABLE": "",
                                      "HOOKBRAKE_DIGEST_MIN_CHARS": "0"}), \
            redirect_stdout(out), redirect_stderr(err):
        run_wrapped_command([_sys.executable, str(script)], session_id="wraprec", cwd=str(tmp_path), config=cfg)
    with sqlite3.connect(cfg.db_path) as conn:
        rows = conn.execute("SELECT reason FROM metrics WHERE event_type='decision_record'").fetchall()
    assert rows, "the wrapper wrote no decision record"
    data = json.loads(rows[-1][0])
    assert data["host"] == "wrapper"
    assert data["mode"] in ("hold", "stream")
    assert set(decision.FIELDS) <= set(data), "the wrapper record is missing schema fields"
    assert data["provider_usage_reference"] is None, "a wrapper sees no provider usage; it must stay null"
