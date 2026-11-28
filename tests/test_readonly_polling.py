import tempfile
import unittest
from pathlib import Path

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.circuit_breaker import READONLY_POLL_LIMIT, _is_readonly_poll, evaluate_pre_tool_loop
from hookbrake.config import HookBrakeConfig
from hookbrake.state import StateStore


def ev(cmd, tool="Bash"):
    return HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name=tool, tool_input={"command": cmd}, cwd="/tmp")


def first_block(cmd, n):
    with tempfile.TemporaryDirectory() as tmp:
        cfg = HookBrakeConfig(home_dir=Path(tmp), max_identical_retries=3)
        store = StateStore(Path(tmp) / "s.db")
        for i in range(1, n + 1):
            dec, ah, gh, tk = evaluate_pre_tool_loop(ev(cmd), store, cfg, git_hash="same")
            if not dec.allowed:
                return i
            store.record_call("s", "Bash", ah, gh, target_key=tk)
    return None


class TestReadonlyPolling(unittest.TestCase):
    def test_which_commands_count_as_read_only(self):
        yes = ["git status", "git status --short", "git log --oneline -5", "git -C repo status", "git -C 'my repo' diff HEAD~1",
               "git show abc123", "git rev-parse HEAD", "git branch --list", "git remote -v", "git diff --stat main..HEAD"]
        no = ["git status > out.txt", "git status; make", "git status && rm x", "git log | head", "git branch -D old",
              "git branch new-branch", "git commit -m x", "git push", "git diff --output=a.patch", "git log --ext-diff",
              "pytest -x", "git status $(whoami)", "git status `id`", "git reset --hard", "git checkout main", "git remote add o url"]
        for c in yes:
            with self.subTest(c=c):
                self.assertTrue(_is_readonly_poll(ev(c)))
        for c in no:
            with self.subTest(c=c):
                self.assertFalse(_is_readonly_poll(ev(c)))
        self.assertFalse(_is_readonly_poll(ev("git status", tool="Edit")))

    def test_polling_limit_and_normal_limit(self):
        self.assertEqual(first_block("git status --short", 30), READONLY_POLL_LIMIT)
        self.assertEqual(first_block("pytest -x", 10), 3)
        self.assertEqual(first_block("git branch -D old", 10), 3)
        self.assertEqual(first_block("git status > out.txt", 10), 3)


if __name__ == "__main__":
    unittest.main()
