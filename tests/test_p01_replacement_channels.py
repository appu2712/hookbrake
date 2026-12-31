"""P01: what a host can deliver decides what may be recorded.

Three defects, all of the same shape, from the sixth directive's section 5.1.3: "In a hook without replacement
ability, the model sees the original; a post-hook appended note is additional context, not a substitute. Stop
claiming savings for a no-op."

1. Codex and Antigravity have no post-tool replacement channel at all. The hook path still recorded the compaction as
   a saving, so `stats` credited HookBrake for bytes the model kept.
2. Gemini's `decision: deny` + reason does replace the text, but it reports the tool as failed. The directive forbids
   using it to deliver a compressed result (03.8, 5.1); it stays only as a mandatory security action, because a
   secret reaching the model is worse than a false failure mark.
3. The compaction note printed the artifact's absolute path into model context whatever `recovery_pointer` said.

Each test drives the real hook entry point with a host-shaped envelope and then reads what was recorded, because the
claim being tested is about the record, not about a return value.
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import cli  # noqa: E402
from hookbrake.adapters import HarnessType, HookEvent, replacement_channel, replacement_evidence  # noqa: E402

SECRET = "AKIAIOSFODNN7EXAMPLE"


def _big_log() -> str:
    """A failing pytest log well past the digest floor, so compaction is a real decision.

    The passing lines are part of the fixture because the digest-worth rule (compactor.digest_is_worth_it: save 2,000
    characters and be at most half the file) needs a production-representative ratio: with 400 failures and no passing
    output the log is mostly failures, the digest is most of it, and the log passes through - so these tests were
    measuring the absence of a replacement rather than the channel they exist to test.
    """
    lines = ["============================= test session starts ============================="]
    lines += [f"tests/test_mod.py::test_ok_{i} PASSED" for i in range(2000)]
    for i in range(400):
        lines += [
            f"tests/test_mod.py::test_case_{i} ____",
            f"    def test_case_{i}():",
            f"E   assert {i} == {i + 1}",
            f"tests/test_mod.py:{100 + i}: AssertionError",
        ]
    lines.append("=========================== short test summary info ===========================")
    lines += [f"FAILED tests/test_mod.py::test_case_{i} - AssertionError: assert {i} == {i + 1}" for i in range(400)]
    lines.append("400 failed in 12.34s")
    return "\n".join(lines) + "\n"


def _envelope(harness: str, body: str) -> dict:
    base = {
        "session_id": "p01-session",
        "tool_name": "Bash",
        "tool_input": {"command": "pytest -q"},
        "tool_response": {"stdout": body, "exitCode": 1},
        "cwd": ".",
    }
    if harness == "claude":
        base["hook_event_name"] = "PostToolUse"
    elif harness == "gemini":
        base["hook_event_name"] = "AfterTool"
    elif harness == "cursor":
        base["hook_event_name"] = "afterShellExecution"
        base["cursor_version"] = "2026.12.10-bbb5732"
    elif harness == "antigravity":
        base.pop("tool_name")
        base["toolCall"] = {"name": "run_command", "args": {"CommandLine": "pytest -q"}}
    # codex: the generic shape plus the hint on the command line
    return base


def _run_hook(home: Path, harness: str, body: str, extra_env: dict | None = None):
    event = json.dumps(_envelope(harness, body))
    out, err = io.StringIO(), io.StringIO()
    env = {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}
    env.update(extra_env or {})
    stdin = io.TextIOWrapper(io.BytesIO(event.encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
            mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
        code = cli.main(["hook", "--harness", harness])
    return code, out.getvalue(), err.getvalue()


def _accounting(home: Path):
    db = home / "state.db"
    assert db.exists(), "the hook recorded nothing at all"
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT chars_saved, reason, overhead_chars, secrets_redacted FROM metrics "
            "WHERE event_type = 'hook_accounting' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
    assert row is not None, "no hook_accounting row was recorded"
    return {"chars_saved": row[0], "reason": row[1], "overhead": row[2], "secrets": row[3]}


# ---------------------------------------------------------------- capability surface

def test_the_channel_table_names_every_host():
    for harness in HarnessType:
        ev = HookEvent(harness=harness, phase="post_tool", session_id="s", tool_name="Bash")
        channel = replacement_channel(ev)
        if harness in (HarnessType.CODEX, HarnessType.ANTIGRAVITY, HarnessType.GEMINI):
            # Gemini has no optimisation channel at all: its only route is the deny that reports the tool failed.
            assert channel == "", f"{harness} must not have an optimisation replacement channel"
        else:
            assert channel, f"{harness} has a channel; the table lost it"


def test_gemini_deny_is_a_security_channel_only():
    ev = HookEvent(harness=HarnessType.GEMINI, phase="post_tool", session_id="s", tool_name="Bash")
    assert replacement_channel(ev, "optimization") == "", "Gemini deny must not deliver a compressed result"
    assert replacement_channel(ev, "security") == "deny-security"


def test_no_host_claims_live_delivery():
    for harness in HarnessType:
        ev = HookEvent(harness=harness, phase="post_tool", session_id="s", tool_name="Bash")
        assert replacement_evidence(ev) != "live", "no host has been asked whether the field arrives"


# ---------------------------------------------------------------- no channel, no saving

@pytest.mark.parametrize("harness,expected", [("codex", ""), ("antigravity", "{}")])
def test_a_host_without_a_replacement_channel_is_an_exact_no_op(tmp_path, harness, expected):
    """Codex and Antigravity cannot replace a post-tool result, so the hook must do nothing and claim nothing.

    Both return before the compaction pipeline runs. What this test pins is the pair: no replacement field in the
    response, and no accounting row claiming characters the model kept.
    """
    code, out, err = _run_hook(tmp_path, harness, _big_log())
    assert code == 0, err
    assert out.strip() == expected, f"unexpected post-tool response on {harness}: {out!r}"
    db = tmp_path / "state.db"
    rows = []
    if db.exists():
        with sqlite3.connect(db) as conn:
            rows = conn.execute("SELECT chars_saved, reason FROM metrics WHERE event_type = 'hook_accounting'").fetchall()
    assert rows == [], f"a no-op host recorded an accounting claim: {rows}"


# ---------------------------------------------------------------- Gemini: no deny for compression

def test_gemini_compaction_does_not_use_deny(tmp_path):
    code, out, err = _run_hook(tmp_path, "gemini", _big_log())
    assert code == 0, err
    assert '"deny"' not in out, "deny was used to deliver a compressed result"
    rec = _accounting(tmp_path)
    assert rec["chars_saved"] <= 0
    assert "action=passthrough" in rec["reason"]


def test_gemini_still_redacts_a_secret_through_deny(tmp_path):
    """A secret is a mandatory security action: the tool is reported failed rather than the credential reaching the
    model, and the record says which of the two it did."""
    body = _big_log() + f"\nAWS_KEY={SECRET}\n"
    code, out, err = _run_hook(tmp_path, "gemini", body)
    assert code == 0, err
    payload = json.loads(out)
    assert payload.get("decision") == "deny"
    assert SECRET not in payload["reason"], "the redacted text carried the secret"
    rec = _accounting(tmp_path)
    assert "action=deny-for-security" in rec["reason"]
    assert "channel=deny-security" in rec["reason"]
    assert rec["secrets"] == 1


# ---------------------------------------------------------------- hosts that do deliver

def test_claude_delivers_the_replacement_and_credits_it(tmp_path):
    code, out, err = _run_hook(tmp_path, "claude", _big_log())
    assert code == 0, err
    payload = json.loads(out)
    hook_out = payload["hookSpecificOutput"]
    assert "updatedToolOutput" in hook_out, "Claude's documented replacement field is missing"
    assert len(hook_out["updatedToolOutput"]) < len(_big_log())
    rec = _accounting(tmp_path)
    assert rec["chars_saved"] > 0
    assert "action=replace" in rec["reason"]
    assert "delivery=documented" in rec["reason"]


def test_cursor_delivers_but_the_record_says_the_delivery_is_unverified(tmp_path):
    code, out, err = _run_hook(tmp_path, "cursor", _big_log())
    assert code == 0, err
    assert "modified_output" in out
    rec = _accounting(tmp_path)
    assert "action=replace" in rec["reason"]
    # C20 is open for the field this adapter emits, and the one live observation belongs to a different channel
    # (Grok Build's), which now has its own harness. Neither lends evidence to the other.
    assert "delivery=unverified" in rec["reason"], "the emitted Cursor field's delivery is still not established"
    assert "observed=" not in rec["reason"], "Cursor must not inherit Grok Build's observation"


# ---------------------------------------------------------------- the pointer policy

def test_the_default_pointer_puts_no_filesystem_path_in_model_context(tmp_path):
    """Sixth directive / maintainer decision: the artifact stays in the hook log, not in the model's context."""
    code, out, err = _run_hook(tmp_path, "claude", _big_log())
    assert code == 0, err
    payload = json.loads(out)
    hook_out = payload["hookSpecificOutput"]
    note = hook_out.get("additionalContext", "")
    delivered = hook_out.get("updatedToolOutput", "")
    assert str(tmp_path) not in note, f"the home path reached model context: {note[:200]!r}"
    assert str(tmp_path) not in delivered, "the artifact path reached the delivered payload"
    assert "hookbrake artifact" in note or "hookbrake retrieve" in note, "no recovery route was offered"


def test_the_default_recovery_pointer_is_handle():
    from hookbrake.config import HookBrakeConfig

    assert HookBrakeConfig().recovery_pointer == "handle"


# ---------------------------------------------------------------- the Grok Build channel

def test_grok_emits_the_observed_contract(tmp_path):
    """The one channel in this project with a live observation behind it: updatedToolOutput, plus the MCP alias."""
    code, out, err = _run_hook(tmp_path, "grok", _big_log())
    assert code == 0, err
    payload = json.loads(out)
    hook_out = payload["hookSpecificOutput"]
    assert "updatedToolOutput" in hook_out, "the observed field is not the one emitted"
    assert len(hook_out["updatedToolOutput"]) < len(_big_log())
    rec = _accounting(tmp_path)
    assert "channel=updatedToolOutput" in rec["reason"]
    assert "delivery=observed-live-once" in rec["reason"]
    assert "observed=grok-build:" in rec["reason"]


def test_grok_mcp_tool_also_gets_the_mcp_alias(tmp_path):
    ev = _envelope("grok", _big_log())
    ev["tool_name"] = "mcp__server__tool"
    event = json.dumps(ev)
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(event.encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(tmp_path), "HOOKBRAKE_DISABLE": ""}), \
            mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", out), \
            mock.patch.object(sys, "stderr", err):
        code = cli.main(["hook", "--harness", "grok"])
    assert code == 0, err.getvalue()
    payload = json.loads(out.getvalue())
    assert "updatedMCPToolOutput" in payload, "the MCP alias is missing for an mcp__ tool"


def test_the_grok_adapter_is_disabled_until_the_operator_opts_in(tmp_path):
    from hookbrake import installer

    with mock.patch.dict(os.environ, {"HOOKBRAKE_GROK_EXPERIMENTAL": ""}):
        res = installer.install_hooks(grok=True, project_dir=tmp_path)
    assert "not installed" in res["grok"]
    assert not (tmp_path / ".grok" / "hooks").exists(), "an experimental adapter wrote its config without opt-in"

    with mock.patch.dict(os.environ, {"HOOKBRAKE_GROK_EXPERIMENTAL": "1"}):
        res = installer.install_hooks(grok=True, project_dir=tmp_path)
    assert "experimental" in res["grok"]
    written = json.loads((tmp_path / ".grok" / "hooks").read_text(encoding='utf-8'))
    assert set(written["hookbrake"]) == {"PreToolUse", "PostToolUse"}
    assert "hook --harness grok" in json.dumps(written)

    res = installer.install_hooks(grok=True, project_dir=tmp_path, uninstall=True)
    assert res["grok"] == "uninstalled"
    assert "hookbrake" not in json.loads((tmp_path / ".grok" / "hooks").read_text(encoding='utf-8'))
