"""P06.1: session identity, and the sharing mistakes it exists to prevent.

The directive's list of things that must not be conflated is the test list: two checkouts with the same directory
basename, one host id in two integrations, an unknown session, a policy change, a branch change, a linked worktree, and
the literal default that used to put every unscoped run in one bucket.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import session_identity as si  # noqa: E402


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid"))


def _repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    (path / "f.txt").write_text("one\n")
    _git(path, "add", "f.txt")
    _git(path, "commit", "-qm", "one")
    return path


# -- what must never be conflated ------------------------------------------------------------------------------------
def test_two_directories_with_the_same_basename_are_different_sessions(tmp_path):
    a, b = tmp_path / "one" / "app", tmp_path / "two" / "app"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    sa = si.derive("host-1", str(a))
    sb = si.derive("host-1", str(b))
    assert sa.project.label == sb.project.label == "app"
    assert sa.scope_id != sb.scope_id, "a basename is not an identity"


def test_one_host_id_in_two_integrations_is_two_sessions(tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    assert si.derive("host-1", str(d), integration="codex").scope_id != \
        si.derive("host-1", str(d), integration="cursor").scope_id


def test_a_policy_change_starts_a_new_scope(tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    old = si.derive("host-1", str(d), policy_generation="p1")
    new = si.derive("host-1", str(d), policy_generation="p2")
    assert old.scope_id != new.scope_id, "state written under one policy is not reused under another"
    assert new.components["policy_generation"] == "p2"


def test_an_unknown_session_is_declined_rather_than_shared(tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    a = si.derive(None, str(d))
    b = si.derive(None, str(d))
    assert a.source == si.NONE and not a.stateful and not b.stateful
    assert a.scope_id != b.scope_id, "no identity means no shared bucket, not a default one"
    assert "declined" in a.reason


def test_the_same_inputs_derive_the_same_scope(tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    assert si.derive("host-1", str(d)).scope_id == si.derive("host-1", str(d)).scope_id


# -- what may be shared, and on what terms --------------------------------------------------------------------------
def test_a_wrap_invocation_is_scoped_to_the_project(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert si.invocation_scope(str(a)).stateful, "the wrap CLI's own project scope is an explicit invocation identity"
    assert si.invocation_scope(str(a)).scope_id == si.invocation_scope(str(a)).scope_id
    assert si.invocation_scope(str(a)).scope_id != si.invocation_scope(str(b)).scope_id


def test_a_branch_change_is_a_different_scope(tmp_path):
    repo = _repo(tmp_path / "repo")
    main = si.derive("host-1", str(repo))
    _git(repo, "checkout", "-qb", "feature")
    feature = si.derive("host-1", str(repo))
    assert main.project.branch == "main" and feature.project.branch == "feature"
    assert main.scope_id != feature.scope_id


def test_a_linked_worktree_is_a_different_scope(tmp_path):
    repo = _repo(tmp_path / "repo")
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", str(wt), "-b", "wt-branch")
    assert si.derive("host-1", str(repo)).scope_id != si.derive("host-1", str(wt)).scope_id


def test_the_revision_is_recorded_but_does_not_change_the_scope(tmp_path):
    """A commit must not throw the session's state away; it must make the recorded revision current."""
    repo = _repo(tmp_path / "repo")
    before = si.derive("host-1", str(repo))
    (repo / "f.txt").write_text("two\n")
    _git(repo, "add", "f.txt")
    _git(repo, "commit", "-qm", "two")
    after = si.derive("host-1", str(repo))
    assert before.scope_id == after.scope_id
    assert before.project.revision and after.project.revision != before.project.revision


# -- what must never reach the model or a log -----------------------------------------------------------------------
def test_the_scope_id_and_description_carry_no_path_or_host_id(tmp_path):
    d = tmp_path / "secret-project"
    d.mkdir()
    scope = si.derive("host-conversation-abc123", str(d), integration="codex", policy_generation="p1")
    text = scope.scope_id + " " + scope.describe() + " " + " ".join(scope.components.values())
    assert str(tmp_path) not in text
    assert "host-conversation-abc123" not in text
    assert scope.scope_id.startswith(si.SCOPE_PREFIX)


def test_the_components_are_shareable_by_construction(tmp_path):
    repo = _repo(tmp_path / "repo")
    comps = si.derive("host-1", str(repo), integration="codex").components
    assert comps["project"] == "repo" and comps["branch"] == "main"
    assert all("/" not in v and "\\" not in v for v in comps.values())


def test_a_directory_with_no_vcs_still_derives_an_exact_identity(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    scope = si.derive("host-1", str(d))
    assert scope.project.vcs == "none" and scope.project.exact
    assert scope.stateful


def test_a_missing_directory_does_not_raise(tmp_path):
    scope = si.derive("host-1", str(tmp_path / "does-not-exist"))
    assert scope.scope_id.startswith(si.SCOPE_PREFIX)
    assert not scope.project.exact
