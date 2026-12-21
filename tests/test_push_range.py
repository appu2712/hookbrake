"""Row 65: a push carries the branch, not the tip diff.

Four rows, and the fourth is the one a tree check cannot see: a credential committed and then removed is still in the
range and still gets pushed.

Each test builds a real throwaway git repo. Nothing here executes a payload: the only commands that run are git
plumbing in a temp directory, and the guard is asked for a verdict, never for an action.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import staged  # noqa: E402
from hookbrake.syntax.parse import parse_posix  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def _git(repo, *args):
    return subprocess.run(GIT + list(args), cwd=str(repo), capture_output=True, text=True, check=True).stdout


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "app.py").write_text("print('hi')\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return root


def _push(repo):
    return staged.egress_of_a_secret(parse_posix("git push origin main"), str(repo))


def test_a_credential_three_commits_back_with_a_clean_tip_is_caught(repo):
    (repo / ".env").write_text("TOKEN=1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "add env")
    (repo / ".env").unlink()
    (repo / "app.py").write_text("print('hi')\nprint('there')\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "clean up")
    (repo / "app.py").write_text("print('hi')\nprint('there')\nprint('again')\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "more work")
    assert not (repo / ".env").exists(), "the tip is clean, which is the point"
    found = _push(repo)
    assert found, "a credential in the pushed range was not seen by a tip-diff check"


def test_a_credential_in_the_only_commit_is_caught(repo):
    (repo / ".npmrc").write_text("//registry.npmjs.org/:_authToken=abc\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "add npmrc")
    assert _push(repo)


def test_a_clean_branch_is_allowed(repo):
    (repo / "app.py").write_text("print('clean')\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "work")
    assert _push(repo) is None


def test_a_credential_committed_then_removed_still_denies(repo):
    (repo / ".env").write_text("SECRET=2\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "oops")
    (repo / ".env").unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "remove it")
    # The blob is still in the range, so the push still carries it. A tree listing at HEAD says clean.
    assert _push(repo)


def test_the_depth_bound_denies_and_names_the_setting(repo, monkeypatch):
    """Past the bound the answer is not knowable in a hook's time budget, so it refuses rather than guesses."""
    monkeypatch.setattr(staged, "PUSH_HISTORY_DEPTH", 2)
    for i in range(4):
        (repo / f"f{i}.py").write_text(f"x = {i}\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", f"c{i}")
    assert staged._push_committed_secret(str(repo), depth=2) == staged.HISTORY_TOO_DEEP


def test_the_too_deep_message_names_the_setting(tmp_path, monkeypatch):
    """The deny has to tell the user what to raise, or it is just an obstacle."""
    from hookbrake.cli import main

    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c")
    for i in range(3):
        (repo / f"f{i}.py").write_text(f"x = {i}\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", f"c{i}")
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "home"))
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text("push_history_depth = 1\n", encoding="utf-8")
    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                          "tool_input": {"command": "git push origin main"}, "cwd": str(repo)})
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    err = io.StringIO()
    monkeypatch.setattr("sys.stderr", err)
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = main(["hook", "--harness", "claude"])
    blob = out.getvalue() + err.getvalue()
    assert code == 2, blob[:300]
    assert "push_history_depth" in blob
