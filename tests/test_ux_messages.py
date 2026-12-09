"""First-run friendliness: a blocked user is told the way out, and `--help` explains every command."""

from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from pathlib import Path

from hookbrake.adapters import HarnessType, HookEvent, format_hook_decision
from hookbrake.cli import build_parser
from hookbrake.config import HookBrakeConfig
from hookbrake.doctor import format_report, next_step, run_doctor


def _event() -> HookEvent:
    return HookEvent(
        harness=HarnessType.CLAUDE,
        phase="pre_tool",
        session_id="s",
        tool_name="Bash",
        tool_input={"command": "rm -rf /"},
    )


def _deny_reason(reason: str) -> str:
    _, out = format_hook_decision(_event(), "deny", reason=reason)
    return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]


class TestDenySaysHowToAllow(unittest.TestCase):
    def test_destructive_rule_names_its_switch(self):
        text = _deny_reason("[hookbrake:destructive-rm] Recursive force-delete targeting root.")
        self.assertIn("block_destructive_commands", text)
        self.assertIn("hookbrake config set", text)

    def test_exfiltration_rule_names_its_switch(self):
        self.assertIn("block_exfiltration", _deny_reason("[hookbrake:exfil] blocked"))

    def test_loop_breaker_names_the_limit(self):
        text = _deny_reason("[hookbrake:loop-breaker] Blocked pytest: executed 3 identical times")
        self.assertIn("max_identical_retries", text)

    def test_reason_without_a_rule_tag_is_untouched(self):
        self.assertEqual(_deny_reason("no"), "no")

    def test_hint_is_not_added_twice(self):
        once = _deny_reason("[hookbrake:destructive-rm] x")
        twice = _deny_reason(once)
        self.assertEqual(twice.count("To allow"), 1)

    def test_allow_decisions_are_untouched(self):
        _, out = format_hook_decision(_event(), "allow", warning="[hookbrake:destructive-rm] note")
        self.assertNotIn("To allow", out)


class TestDoctorSaysWhatToDoNext(unittest.TestCase):
    def test_fresh_home_points_at_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = format_report(run_doctor(Path(tmp), HookBrakeConfig()))
        self.assertIn("Next:", text)
        self.assertIn("install --claude", text)

    def test_installed_home_does_not_nag_about_installing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            (home / ".claude" / "settings.json").write_text('{"hooks": "hookbrake hook"}', encoding="utf-8")
            rows = run_doctor(home, HookBrakeConfig())
        self.assertIn("nothing to install", next_step(rows))

    def test_antigravity_is_reported_as_project_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = {r["check"]: r for r in run_doctor(Path(tmp), HookBrakeConfig())}
        self.assertIn("antigravity hook", rows)
        self.assertEqual(rows["antigravity hook"]["status"], "project-level")


class TestHelpIsHelpful(unittest.TestCase):
    def test_every_subcommand_explains_itself(self):
        parser = build_parser()
        subs = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        missing = [name for name, sub in subs.choices.items() if not sub.description]
        self.assertEqual(missing, [])

    def test_top_level_help_has_a_quickstart(self):
        parser = build_parser()
        self.assertIn("Start here:", parser.epilog)
        self.assertIn("hookbrake doctor", parser.epilog)


if __name__ == "__main__":
    unittest.main()
