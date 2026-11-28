import json
import unittest

from hookbrake.adapters import HarnessType, HookEvent, format_hook_decision


def _ev(h, phase):
    return HookEvent(harness=h, phase=phase, session_id="s", tool_name="Bash")


class TestAdapterContracts(unittest.TestCase):
    """Field names follow the vendors' published hook docs (see adapters.py comments)."""

    def test_gemini_aftertool_replaces_output_via_documented_deny_reason(self):
        code, out = format_hook_decision(_ev(HarnessType.GEMINI, "post_tool"), "allow", modified_output="SAFE", warning="w")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["decision"], "deny")
        self.assertEqual(data["reason"], "SAFE")
        self.assertNotIn("modifiedResponse", data)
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
