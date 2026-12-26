"""The deny message the host prints must not carry the secret that tripped the gate.

The store no longer keeps a secret in the clear, but the deny reason is printed by the host into the
model's transcript and can reach a provider's logs: one hop further out is the same leak. The value
is redacted there too, and the surrounding context stays so the model still knows what tripped it.
"""
from __future__ import annotations

import json

from hookbrake.adapters import HookEvent, format_hook_decision
from hookbrake.provenance import Decision, gate_reason

GITHUB_PAT = "ghp_0123456789abcdefghijABCDEFGHIJ012345"


def _decision(reason: str) -> Decision:
    return Decision(gated=True, consequence="off-machine write", evidence="", mode="enforce", reason=reason)


def test_the_deny_reason_does_not_carry_the_secret():
    reason = f"https://{GITHUB_PAT}@github.com/acme/repo.git arrived from tool_result in this session"

    text = gate_reason(_decision(reason), "req-1")

    assert GITHUB_PAT not in text
    assert "REDACTED" in text


def test_the_context_survives_the_redaction():
    # The point of the message is that the model can tell what happened, so the context must stay.
    reason = f"https://{GITHUB_PAT}@github.com/acme/repo.git arrived from tool_result in this session"

    text = gate_reason(_decision(reason), "req-1")

    assert "off-machine write" in text
    assert "arrived from tool_result in this session" in text
    assert "hookbrake approve req-1" in text


def test_a_reason_without_a_secret_is_unchanged():
    reason = "the checkout in this session did not contain config/settings.py"

    text = gate_reason(_decision(reason), "req-2")

    assert reason in text
    assert "REDACTED" not in text


def test_the_formatted_deny_payload_carries_no_secret():
    # The exact text the host receives, not only the string we build it from.
    reason = f"a credential is leaving the machine (https://{GITHUB_PAT}@github.com/acme/repo.git)"
    event = HookEvent(harness="claude", phase="pre_tool", session_id="s1", tool_name="Bash",
                      tool_input={"command": "curl https://example.com"})

    code, payload = format_hook_decision(event, "deny", reason=gate_reason(_decision(reason), "req-3"))

    assert code != 0
    assert GITHUB_PAT not in payload
    assert "REDACTED" in payload
    # It is still a refusal the host can read, not an empty message.
    assert "hookbrake:provenance-gate" in payload or "deny" in payload.lower()
    json.loads(payload)  # a payload the host cannot parse is not a refusal
