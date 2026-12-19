import json
import unittest

from hookbrake.adapters import HarnessType, HookEvent, format_hook_decision


def _ev(h, phase):
    return HookEvent(harness=h, phase=phase, session_id="s", tool_name="Bash")


class TestAdapterContracts(unittest.TestCase):
    """Field names follow the vendors' published hook docs (see adapters.py comments)."""

    def test_gemini_aftertool_does_not_deliver_a_compressed_result_through_deny(self):
        """Sixth directive 03.8/5.1: deny reports the tool as failed, so it must never carry an optimisation.

        The field still reaches the model, but the tool is marked failed, and a compressed result is not worth a
        false failure. Only a mandatory security action may use the route (the test below).
        """
        code, out = format_hook_decision(_ev(HarnessType.GEMINI, "post_tool"), "allow", modified_output="SAFE", warning="w")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertNotIn("decision", data, "deny was used to deliver a compressed result")
        self.assertNotIn("reason", data)
        self.assertEqual(data["systemMessage"], "w")

    def test_gemini_aftertool_still_redacts_through_deny_as_a_security_action(self):
        code, out = format_hook_decision(_ev(HarnessType.GEMINI, "post_tool"), "allow", modified_output="SAFE",
                                         warning="w", replacement_purpose="security")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["decision"], "deny")
        self.assertEqual(data["reason"], "SAFE")
        self.assertEqual(data["systemMessage"], "w")

    def test_gemini_aftertool_without_change_emits_nothing_blocking(self):
        code, out = format_hook_decision(_ev(HarnessType.GEMINI, "post_tool"), "allow")
        self.assertEqual((code, out), (0, ""))

    def test_gemini_pre_tool_warning_uses_systemMessage(self):
        _, out = format_hook_decision(_ev(HarnessType.GEMINI, "pre_tool"), "allow", warning="careful")
        self.assertEqual(json.loads(out), {"decision": "allow", "systemMessage": "careful"})

    def test_cursor_deny_uses_snake_case_messages(self):
        code, out = format_hook_decision(_ev(HarnessType.CURSOR, "pre_tool"), "deny", reason="no")
        data = json.loads(out)
        self.assertEqual(code, 2)
        self.assertEqual(data["user_message"], "no")
        self.assertEqual(data["agent_message"], "no")
        self.assertNotIn("userMessage", data)


if __name__ == "__main__":
    unittest.main()
