"""Scenarios taken from public Reddit and GitHub threads I read in full on 28 Nov 2026 (treated as untrusted text,
paraphrased here, never executed). REPORTED = what the poster says happened; I cannot verify any poster's account.
REPRODUCED = what these tests run against this code. Nothing here ran inside a live harness.
Hazards that only the opt-in strict_policy handles are asserted as allowed in the default profile; the strict-profile assertions are in test_strict_profile_intended.py."""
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

    def test_commit_message_with_key_is_denied_before_running(self):
        """Fixed in the next candidate: git commit and git tag commands carrying a recognised key format are denied."""
        self.assertFalse(_allowed("git commit -m 'fix auth: key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCD'"))
        self.assertFalse(_allowed("git tag -a v1 -m 'sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCD'"))

    def test_git_global_options_with_separate_values_do_not_bypass_the_commit_check(self):
        key = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCD"
        for pre in ("-C repo", "-C 'my repo'", "-c user.name=x", "-c core.pager=cat -C .", "--git-dir=.git", "--git-dir .git --work-tree ."):
            self.assertFalse(_allowed(f"git {pre} commit -m 'k {key}'"), pre)
            self.assertFalse(_allowed(f"git {pre} tag -m '{key}' v1"), pre)
        self.assertTrue(_allowed("git -C repo commit -m 'fix auth'"))
        self.assertTrue(_allowed("git log --grep commit"))

    def test_root_and_home_glob_variants_are_denied(self):
        for c in ("rm -rf /*", "rm -rf -- /*", "rm -rf /*/", "rm -rf /.*", "rm -rf ~/.*", "rm -rf ${HOME}/*", "rm -rf $HOME/*", "rm -r -f /*"):
            self.assertFalse(_allowed(c), c)
        for c in ("rm -rf /tmp/x", "rm -rf ./dist/*.o", "rm -rf node_modules", "rm -rf ./build/*", "rm -- ./file"):
            self.assertTrue(_allowed(c), c)

    def test_ordinary_commit_message_still_allowed(self):
        self.assertTrue(_allowed("git commit -m 'fix auth: rotate the key and add a test'"))
        self.assertTrue(_allowed("git commit -m 'docs: explain sk- prefixed keys'"))

    def test_env_dump_commands_default_profile_allows(self):
        """Default profile (product decision, strict_policy denies): printenv, env and echo $KEY are allowed. A commenter in the same thread notes
        deny rules are easy to route around (e.g. other languages printing the environment), so redaction matters more."""
        self.assertTrue(_allowed("printenv"))  # opt-in: denied only with strict_policy


class TestInlineKeyInCommand(unittest.TestCase):
    """REPORTED (https://www.reddit.com/r/vibecoding/comments/1u87s5y/psa_a_committed_claude_code_settingslocaljson/):
    a command with a key inline was approved, then saved with the key into settings.local.json and committed; the poster
    says about 121,000 provider credits were used in a day. HookBrake does not touch the permission file itself."""

    def test_reproduced_known_prefix_inline_key_in_echoed_text_redacted(self):
        red = redact_secrets("ANTHROPIC_API_KEY=sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCD node run.js").text
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz0123456789", red)

    def test_provider_key_without_known_prefix_redacted_only_in_strict(self):
        """Default profile: the provider key in the report has no format HookBrake knows, and generic NAME=value is not redacted."""
        key = "sk_0123456789abcdef0123456789abcdef01234567"
        self.assertIn(key, redact_secrets(f"ELEVENLABS_API_KEY={key} node script.js").text)
        self.assertNotIn(key, redact_secrets(f"ELEVENLABS_API_KEY={key} node script.js", strict=True).text)


class TestUncommittedWorkLoss(unittest.TestCase):
    """REPORTED (https://www.reddit.com/r/ClaudeCode/comments/1raplu8/blocking_rm_didnt_stop_claude_from_deleting_my/):
    an agent ran git reset --hard and lost an hour of uncommitted work; the poster says blocking one command just led it to
    another. REPRODUCED: these destructive git forms are allowed today."""

    def test_destructive_git_forms_default_profile_allows(self):
        for c in ("git reset --hard", "git clean -fd", "git checkout -- .", "git restore ."):
            self.assertTrue(_allowed(c), c)  # opt-in: denied only with strict_policy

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
        self.assertEqual(self._run(["make build"] * 4)[-1], False)

    def test_cosmetic_variants_count_as_the_same_command(self):
        """Fixed in the next candidate: extra spaces and quote style no longer hide a repeat."""
        self.assertFalse(self._run(["make build", "make  build", "make 'build'", 'make "build"'])[-1])

    def test_different_arguments_are_still_different_commands(self):
        """Guard against over-folding: quoting that changes the argument list must not merge commands."""
        from hookbrake.circuit_breaker import _hash_args

        h = lambda c: _hash_args("Bash", {"command": c})
        self.assertNotEqual(h('echo "a b"'), h("echo a b"))
        self.assertNotEqual(h('echo "$HOME"'), h("echo '$HOME'"))
        self.assertNotEqual(h('echo "*"'), h("echo *"))
        self.assertNotEqual(h("echo $(date)"), h("echo '$(date)'"))
        self.assertEqual(h("git log"), h("git   'log'"))
        self.assertNotEqual(_hash_args("Read", {"file_path": "a"}), _hash_args("Read", {"file_path": "b"}))

    def test_read_only_polling_while_waiting_is_not_a_loop(self):
        """Commenters: re-running git status while waiting on a deploy is legitimate. Read-only local git inspection now has
        a higher repeat limit (20); see tests/test_readonly_polling.py for the boundaries."""
        self.assertTrue(all(self._run(["git status --short"] * 5)))


if __name__ == "__main__":
    unittest.main()
