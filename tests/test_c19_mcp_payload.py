"""Audit finding C19: every MCP tool result carried the payload twice.

`content[0].text` held `json.dumps(payload)` and `structuredContent` held the same object, so every MCP call sent the
payload twice. Both protocol revisions this server speaks define `structuredContent`, so the duplicate is a
compatibility choice, not a requirement. It is now a switch: the default keeps it (a live host is needed to prove the
host reads the structured field), and turning it off sends one representation.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import mcp_server as m  # noqa: E402

PAYLOAD = {"command": "ls", "verdict": "allow", "notes": "x" * 500}


def test_C19_the_default_still_sends_both_representations(monkeypatch):
    monkeypatch.setattr(m, "_duplicate_payload", lambda: True)
    res = m._text_result(PAYLOAD, is_error=False, modern=True)
    assert json.loads(res["content"][0]["text"]) == PAYLOAD
    assert res["structuredContent"] == PAYLOAD


def test_C19_switched_off_sends_one_representation(monkeypatch):
    monkeypatch.setattr(m, "_duplicate_payload", lambda: False)
    res = m._text_result(PAYLOAD, is_error=False, modern=True)
    assert res["structuredContent"] == PAYLOAD
    assert res["content"][0]["text"] == "ok", "the text block must not be a second copy of the payload"
    assert len(json.dumps(res)) < len(json.dumps(PAYLOAD)) + 200, "the duplicate is still on the wire"


def test_C19_switched_off_keeps_a_readable_summary_when_one_is_given(monkeypatch):
    monkeypatch.setattr(m, "_duplicate_payload", lambda: False)
    res = m._text_result({"summary": "command allowed", "verdict": "allow"}, is_error=False, modern=False)
    assert res["content"][0]["text"] == "command allowed"
    assert res["structuredContent"]["verdict"] == "allow"


def test_C19_an_error_result_is_labelled_when_switched_off(monkeypatch):
    monkeypatch.setattr(m, "_duplicate_payload", lambda: False)
    res = m._text_result({"error": "config_error"}, is_error=True, modern=False)
    assert res["isError"] is True and res["content"][0]["text"] == "error"


def test_C19_the_measured_duplication(monkeypatch):
    """What the finding is about, as a number: the duplicated bytes per call."""
    monkeypatch.setattr(m, "_duplicate_payload", lambda: True)
    both = len(json.dumps(m._text_result(PAYLOAD, is_error=False, modern=True)))
    monkeypatch.setattr(m, "_duplicate_payload", lambda: False)
    one = len(json.dumps(m._text_result(PAYLOAD, is_error=False, modern=True)))
    assert both > one * 1.4, f"duplication is {both - one} bytes of {both} ({(both - one) / both:.0%})"
