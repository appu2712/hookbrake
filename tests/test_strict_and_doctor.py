import tempfile
import unittest
from pathlib import Path

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig
from hookbrake.doctor import run_doctor
from hookbrake.firewall import check_pre_tool_firewall
from hookbrake.redactor import redact_secrets


def _ok(cmd, **kw):
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
    return check_pre_tool_firewall(ev, HookBrakeConfig(**kw)).allowed


class TestDefaultSystemPathRm(unittest.TestCase):
    def test_system_dirs_denied_by_default(self):
        for c in ("rm -rf /usr", "rm -rf /usr/*", "rm -rf /bin", "rm -rf /etc/", "rm -fr /var", "sudo rm -rf /home"):
            self.assertFalse(_ok(c), c)

    def test_scoped_paths_allowed(self):
        for c in ("rm -rf /tmp/x", "rm -rf /usr/local/share/mything", "rm -rf ./usr", "rm -rf /home/me/proj/build", "rm -rf node_modules"):
            self.assertTrue(_ok(c), c)


class TestStrictPolicy(unittest.TestCase):
    # An infrastructure or database destroy is NOT strict-only: the decision was that both deny by default, because a
    # wiped bucket or database is not made safer by a setting. What stays in the strict band is the local, routine work.
    CASES = ["git reset --hard", "git reset --hard HEAD~1", "git clean -fd", "git checkout -- .", "git restore .",
             "printenv", "env", "cd x && env", "env | sort"]
    ALWAYS_DENIED = ["terraform destroy -auto-approve", "kubectl delete namespace prod", "psql -c 'DROP DATABASE app'"]
    FINE = ["git reset --soft HEAD~1", "git reset file.py", "git clean -n", "git restore file.py", "terraform plan", "kubectl get ns",
            "env FOO=1 pytest", "git status", "echo environment", "printenv HOME"]

    def test_off_by_default(self):
        for c in self.CASES:
            self.assertTrue(_ok(c), c)
        for c in self.ALWAYS_DENIED:
            self.assertFalse(_ok(c), f"{c} must deny even with strict_policy off")

    def test_on_denies_and_leaves_normal_commands(self):
        for c in self.CASES:
            self.assertFalse(_ok(c, strict_policy=True), c)
        for c in self.FINE:
            self.assertTrue(_ok(c, strict_policy=True), c)

    def test_generic_secret_redaction_only_when_strict(self):
        t = "MY_SERVICE_TOKEN=a1b2c3d4e5f60718293a4b5c6d7e8f90\nSECRET_KEY=django-insecure-9x8y7z6w5v4u3t2s1r0q\npassword=hunter2hunter2 node app.js"
        self.assertEqual(redact_secrets(t).count, 0)
        r = redact_secrets(t, strict=True)
        self.assertEqual(r.count, 3)
        for s in ("a1b2c3d4e5f60718293a4b5c6d7e8f90", "django-insecure-9x8y7z6w5v4u3t2s1r0q", "hunter2hunter2"):
            self.assertNotIn(s, r.text)

    def test_generic_redaction_leaves_placeholders_and_short_values(self):
        for t in ("API_KEY=$API_KEY", "TOKEN=<your-token-here>", "PASSWORD=changeme-changeme", "TOKEN_COUNT=5", "SECRET_FILE=./s", "the secret is out"):
            self.assertEqual(redact_secrets(t, strict=True).count, 0, t)

    def test_commit_with_generic_secret_denied_only_when_strict_policy(self):
        # The 16 Dec decision made strict *redaction* the default, not strict policy: blocking commands stays opt-in.
        c = "git commit -m 'set PASSWORD=hunter2hunter2'"
        self.assertTrue(_ok(c))
        self.assertFalse(_ok(c, strict_policy=True))


class TestDoctor(unittest.TestCase):
    def test_reports_unknown_for_containment_and_never_writes(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / ".claude").mkdir()
            (home / ".claude" / "settings.json").write_text('{"hooks": {"PreToolUse": [{"command": "hookbrake hook"}]}}')
            before = sorted(p.name for p in home.rglob("*"))
            rows = {r["check"]: r for r in run_doctor(home, HookBrakeConfig())}
            self.assertEqual(sorted(p.name for p in home.rglob("*")), before)
            self.assertEqual(rows["claude hook"]["status"], "hook entry present")
            self.assertEqual(rows["gemini hook"]["status"], "not installed")
            for k in ("claude sandbox", "gemini sandbox", "codex sandbox", "container or VM"):
                self.assertEqual(rows[k]["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
