import unittest

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig
from hookbrake.firewall import check_pre_tool_firewall


class TestDeletePrimaryBranch(unittest.TestCase):
    """Deleting main or master on a remote is denied. This is accident prevention for common spellings, not a security boundary."""

    def setUp(self):
        self.cfg = HookBrakeConfig()

    def _allowed(self, cmd):
        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
        return check_pre_tool_firewall(ev, self.cfg)

    def test_denied_forms(self):
        for bad in (
            "git push origin :main",
            "git push origin :master",
            "git push origin :refs/heads/main",
            "git push upstream :refs/heads/master",
            "git push --delete origin main",
            "git push origin --delete master",
            "git push -d origin main",
            "git push origin -d refs/heads/main",
            "git push origin :main :feature",
            "git push origin :feature :main",
            "git -C repo push origin :main",
            "cd repo && git push origin :main",
            'git push origin ":main"',
        ):
            with self.subTest(cmd=bad):
                r = self._allowed(bad)
                self.assertFalse(r.allowed)
                self.assertEqual(r.rule_id, "force-push-primary")

    def test_global_git_options_before_push(self):
        for bad in ("git -C repo push --force origin main", "git -c user.name=x push origin +main", "git -C repo push --delete origin master"):
            with self.subTest(cmd=bad):
                self.assertFalse(self._allowed(bad).allowed)
        for ok in ("git -C repo push origin feature", "git -C repo status && echo push --force main"):
            with self.subTest(cmd=ok):
                self.assertTrue(self._allowed(ok).allowed)

    def test_unrelated_pushes_stay_allowed(self):
        for ok in (
            "git push origin main",
            "git push origin feature/main",
            "git push origin :feature",
            "git push origin :main-fix",
            "git push origin :feature/main",
            "git push origin :refs/tags/main",
            "git push origin :v1.0",
            "git push --delete origin feature/x",
            "git push -d origin old-branch",
            "git push --delete origin main-fix",
            "git push --delete origin release/main",
            "git push main feature",
            "git push --delete main feature",
            "git push --dry-run origin feature",
            "git push -u origin feature",
            "git push --force-with-lease origin feature",
            "echo :main",
            "git branch -d main-fix",
            "git branch -D main",
        ):
            with self.subTest(cmd=ok):
                self.assertTrue(self._allowed(ok).allowed, f"False positive: {ok}")

    def test_known_limits(self):
        # Not covered: building the ref at run time, other tools, aliases, `git push --mirror`, deleting through a hosting API.
        for gap in ('git push origin ":$B"', "git push --mirror origin", "gh api -X DELETE repos/o/r/git/refs/heads/main"):
            with self.subTest(cmd=gap):
                self.assertTrue(self._allowed(gap).allowed)


if __name__ == "__main__":
    unittest.main()


class TestDocumentedPushRuleLimits(unittest.TestCase):
    """Pins the limits named in the README so a change to them is deliberate."""

    def setUp(self):
        self.cfg = HookBrakeConfig()

    def ok(self, cmd):
        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash", tool_input={"command": cmd})
        return check_pre_tool_firewall(ev, self.cfg).allowed

    def test_known_gaps_allowed(self):
        for cmd in ("git push --force-with-lease origin main", "git push origin +HEAD:main", "git push origin +refs/heads/main:refs/heads/main"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.ok(cmd))

    def test_known_overblocking_denied(self):
        for cmd in ("echo 'git push --force origin main'", "git push --force --dry-run origin main", "git push -n --force origin main"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.ok(cmd))
