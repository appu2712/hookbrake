"""Regression tests for the findings of the independent audit executed against 29adb0e (0.5.10).

One class per finding, named by the audit's ID, with the reproduction the audit printed. Each test fails on
29adb0e and passes with the fix; docs/audit/trust-readiness-register.md carries the same reproduction and
names the test.
"""
from __future__ import annotations

import base64
import unittest

from hookbrake.adapters import HookEvent, HarnessType
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall


def _event(tool: str, payload: dict, harness: HarnessType = HarnessType.CLAUDE, cwd: str = "/tmp") -> HookEvent:
    return HookEvent(harness, "pre_tool", "t", tool, payload, cwd=cwd)


def _check(cmd: str, field: str = "command", harness: HarnessType = HarnessType.CLAUDE, **cfg) -> object:
    return check_pre_tool_firewall(_event("Bash", {field: cmd}, harness), HookBrakeConfig(**cfg))


class Sec01EncodedPayloadDoesNotAllowTheOuterCommand(unittest.TestCase):
    """SEC-01: an encoded payload that decoded clean returned allow for the whole command line."""

    def test_destructive_command_before_a_clean_payload_is_denied(self):
        r = _check("rm -rf / && echo aGVsbG8= | base64 -d")
        self.assertFalse(r.allowed, "a clean encoded payload allowed the destructive command before it")
        self.assertEqual(r.rule_id, "delete-system-root")

    def test_destructive_command_after_a_clean_payload_is_denied(self):
        r = _check("echo aGVsbG8= | base64 -d && rm -rf /")
        self.assertFalse(r.allowed, "a clean encoded payload allowed the destructive command after it")
        self.assertEqual(r.rule_id, "delete-system-root")

    def test_a_clean_payload_alone_is_still_allowed(self):
        r = _check("echo aGVsbG8= | base64 -d")
        self.assertTrue(r.allowed, "the fix must not refuse a harmless decode")

    def test_a_payload_that_decodes_to_a_delete_is_still_denied(self):
        payload = base64.b64encode(b"rm -rf /").decode()
        r = _check(f"echo {payload} | base64 -d | sh")
        self.assertFalse(r.allowed)
        self.assertIn(r.rule_id, ("pipe-to-shell", "delete-system-root"))

    def test_the_payload_verdict_is_reported_in_terms_of_the_payload(self):
        payload = base64.b64encode(b"rm -rf /").decode()
        r = _check(f"echo {payload} | base64 -d && echo hi")
        self.assertFalse(r.allowed)
        self.assertIn("decodes to", r.reason)

    def test_the_strictest_verdict_wins_between_payload_and_outer_command(self):
        payload = base64.b64encode(b"rm -rf /").decode()
        r = _check(f"echo {payload} | base64 -d && echo hi")
        self.assertFalse(r.allowed)
        self.assertEqual(r.rule_id, "delete-system-root")


if __name__ == "__main__":
    unittest.main()
