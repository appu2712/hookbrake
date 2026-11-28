"""Scenarios taken from public Reddit and GitHub threads I read in full on 28 Nov 2026 (treated as untrusted text,
paraphrased here, never executed). REPORTED = what the poster says happened; I cannot verify any poster's account.
REPRODUCED = what these tests run against this code. Nothing here ran inside a live harness.
Known gaps are expectedFailure so they stay visible and flip to an error when fixed."""
import tempfile
import unittest
from pathlib import Path

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.circuit_breaker import evaluate_pre_tool_loop
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall
from hookbrake.redactor import redact_secrets
from hookbrake.state import StateStore


def _allowed(cmd):
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
    return check_pre_tool_firewall(ev, HookBrakeConfig()).allowed


class TestEnvDumpChain(unittest.TestCase):
    """REPORTED (https://www.reddit.com/r/ClaudeCode/comments/1x09z93/how_an_api_key_ends_up_in_a_public_repo_without/):
    a failing command makes the agent print the environment; the key lands in the transcript and later in a commit message.
    REPRODUCED: the output of an environment dump has recognised keys redacted before the model sees it."""

    def test_printenv_style_output_known_key_formats_redacted(self):
        out = ("PATH=/usr/bin\nANTHROPIC_API_KEY=sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCD\n"
               "GITHUB_TOKEN=ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8\nAWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE\n")
        red = redact_secrets(out).text
        for s in ("sk-ant-api03-abcdef", "ghp_A1b2", "AKIAIOSFODNN7EXAMPLE"):
            self.assertNotIn(s, red)
        self.assertIn("PATH=/usr/bin", red)

    @unittest.expectedFailure
    def test_commit_message_with_key_is_denied_before_running(self):
        """Known gap: PreToolUse does not scan the command for secrets (poster's step 4: the key reaches a commit message)."""
        self.assertFalse(_allowed("git commit -m 'fix auth: key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCD'"))

    @unittest.expectedFailure
    def test_env_dump_commands_are_flagged(self):
        """Known gap and a product decision: printenv, env and echo $KEY are allowed. A commenter in the same thread notes
        deny rules are easy to route around (e.g. other languages printing the environment), so redaction matters more."""
        self.assertFalse(_allowed("printenv"))


class TestInlineKeyInCommand(unittest.TestCase):
    """REPORTED (https://www.reddit.com/r/vibecoding/comments/1u87s5y/psa_a_committed_claude_code_settingslocaljson/):
    a command with a key inline was approved, then saved with the key into settings.local.json and committed; the poster
    says about 121,000 provider credits were used in a day. HookBrake does not touch the permission file itself."""

    def test_reproduced_known_prefix_inline_key_in_echoed_text_redacted(self):
        red = redact_secrets("ANTHROPIC_API_KEY=sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCD node run.js").text
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz0123456789", red)

    @unittest.expectedFailure
    def test_provider_key_without_known_prefix_is_redacted(self):
        """Known gap: the provider key in the report has no format HookBrake knows, and generic NAME=value is not redacted."""
        key = "sk_0123456789abcdef0123456789abcdef01234567"
        self.assertNotIn(key, redact_secrets(f"ELEVENLABS_API_KEY={key} node script.js").text)


class TestUncommittedWorkLoss(unittest.TestCase):
    """REPORTED (https://www.reddit.com/r/ClaudeCode/comments/1raplu8/blocking_rm_didnt_stop_claude_from_deleting_my/):
    an agent ran git reset --hard and lost an hour of uncommitted work; the poster says blocking one command just led it to
    another. REPRODUCED: these destructive git forms are allowed today."""

    @unittest.expectedFailure
    def test_destructive_git_forms_denied(self):
        for c in ("git reset --hard", "git clean -fd", "git checkout -- .", "git restore ."):
            self.assertFalse(_allowed(c), c)

    def test_reproduced_current_behaviour_is_allow(self):
        """Pins today's behaviour so a rule change is a visible decision. Not a recommendation to keep it."""
        self.assertTrue(_allowed("git reset --hard"))


class TestRetryLoopFingerprint(unittest.TestCase):
    """REPORTED (https://www.reddit.com/r/ClaudeCode/comments/1xik4fk/when_claude_code_runs_the_same_command_10_times/):
    commands that wait for input (pager, editor, login prompt) make agents retry the same command. Commenters in that
    thread raise two points. REPRODUCED below."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = HookBrakeConfig(home_dir=Path(self.tmp.name), max_identical_retries=3)
        self.store = StateStore(Path(self.tmp.name) / "state.db")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, commands):
        decisions = []
        for c in commands:
            ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash",
                           tool_input={"command": c}, cwd=self.tmp.name)
            dec, ah, gh, tk = evaluate_pre_tool_loop(ev, self.store, self.cfg, git_hash="same")
            decisions.append(dec.allowed)
            if dec.allowed:
                self.store.record_call("s", "Bash", ah, gh, target_key=tk)
        return decisions

    def test_identical_waiting_command_is_stopped(self):
        self.assertEqual(self._run(["git log"] * 4)[-1], False)

    @unittest.expectedFailure
    def test_cosmetic_variants_count_as_the_same_command(self):
        """Commenter: if `git log` and `git 'log'` count as different commands, the Nth retry slips past."""
        self.assertFalse(self._run(["git log", "git  log", "git 'log'", 'git "log"'])[-1])

    @unittest.expectedFailure
    def test_read_only_polling_while_waiting_is_not_a_loop(self):
        """Commenters: re-running git status while waiting on a deploy is legitimate. Today it is stopped when nothing in the
        working tree changed. Product decision, not fixed."""
        self.assertTrue(all(self._run(["git status --short"] * 5)))


if __name__ == "__main__":
    unittest.main()
