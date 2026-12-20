"""Corrections from the supervisor's inspection: containment, ambiguity, and honest decoding.

Three defects, each with a synthetic fixture that would have caught it:

1. a join could read outside its root, through a symlinked file or directory, or through a `..` path passed as the
   declaration file;
2. an ambiguous route mapping was resolved by taking the first match, which is a guess presented as a fact;
3. undecodable files were read with replacement characters, so the search silently answered from rewritten content.

The rule the tests enforce: a join reads only regular files inside the root, refuses to choose between candidates, and
says so when it declined content instead of pretending the search was exhaustive.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from hookbrake import factjoin
from conftest import requires_posix_permissions, same_path, same_paths  # noqa: E402


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "svc").mkdir(parents=True)
    (root / "svc" / "router.py").write_text('ROUTES = {"/r1": "svc.a"}\n', encoding="utf-8")
    (root / "svc" / "a.py").write_text("def handle():\n    return fetch(timeout=0)\n", encoding="utf-8")
    (root / "requirements.txt").write_text("requests==2.31.0\n", encoding="utf-8")
    (root / "svc" / "lock.txt").write_text("requests==2.28.0\n", encoding="utf-8")
    return root


def _symlinks_work(tmp_path) -> bool:
    """Whether this platform lets the test create a symlink at all (Windows needs a privilege for it)."""
    try:
        (tmp_path / "probe-target").write_text("x", encoding="utf-8")
        os.symlink(tmp_path / "probe-target", tmp_path / "probe-link")
        return True
    except (OSError, NotImplementedError):
        return False


def test_a_symlinked_file_outside_the_root_is_never_read(tmp_path):
    if not _symlinks_work(tmp_path):
        pytest.skip("this platform will not create a symlink for the test: the premise cannot be built")
    root = _repo(tmp_path)
    outside = tmp_path / "outside-secret.txt"
    outside.write_text('ROUTES = {"/r1": "svc.evil"}\nrequests==9.9.9\n', encoding="utf-8")
    os.symlink(outside, root / "svc" / "linked.py")
    joined = factjoin.module_setting_for_route(root, "/r1", "timeout")
    assert "svc.evil" not in joined.render(), "a symlink out of the tree must not contribute a mapping"
    assert joined.found and same_path("svc/a.py", joined.render())
    assert "linked.py" not in joined.render()


def test_a_symlinked_directory_outside_the_root_is_not_traversed(tmp_path):
    root = _repo(tmp_path)
    outside = tmp_path / "outside-dir"
    outside.mkdir()
    (outside / "elsewhere.py").write_text('ROUTES = {"/r2": "svc.other"}\n', encoding="utf-8")
    os.symlink(outside, root / "linked-dir")
    joined = factjoin.module_setting_for_route(root, "/r2", "timeout")
    assert not joined.found and "svc.other" not in joined.render()


@pytest.mark.parametrize("declared", ["../outside.txt", "/etc/passwd", "svc/../../outside.txt"])
def test_a_declaration_path_outside_the_root_is_refused(tmp_path, declared):
    root = _repo(tmp_path)
    (tmp_path / "outside.txt").write_text("requests==9.9.9\n", encoding="utf-8")
    for joined in (factjoin.lockfile_conflict(root, declared, "requests"),
                   factjoin.declaration_conflicts(root, declared)):
        assert joined.found is False
        assert "inside this root" in joined.note, joined.note


def test_an_ambiguous_route_mapping_is_refused_with_every_candidate(tmp_path):
    root = _repo(tmp_path)
    (root / "svc" / "second_router.py").write_text('ROUTES = {"/r1": "svc.b"}\n', encoding="utf-8")
    (root / "svc" / "b.py").write_text("def handle():\n    return fetch(timeout=5)\n", encoding="utf-8")
    joined = factjoin.module_setting_for_route(root, "/r1", "timeout")
    assert joined.found is False, "two different modules for one route is not an answer"
    assert "svc.a" in joined.render() and "svc.b" in joined.render()
    assert "the caller must choose" in joined.note


def test_the_same_route_mapped_twice_in_one_file_is_also_ambiguous(tmp_path):
    root = _repo(tmp_path)
    (root / "svc" / "router.py").write_text('ROUTES = {"/r1": "svc.a", "/r1": "svc.c"}\n', encoding="utf-8")
    (root / "svc" / "c.py").write_text("def handle():\n    return fetch(timeout=1)\n", encoding="utf-8")
    joined = factjoin.module_setting_for_route(root, "/r1", "timeout")
    assert joined.found is False and "the caller must choose" in joined.note


def test_undecodable_content_is_declined_not_replaced(tmp_path):
    root = _repo(tmp_path)
    (root / "svc" / "lock.txt").write_bytes(b"requests==2.28.0\n\xff\xfe broken\n")
    joined = factjoin.declaration_conflicts(root, "requirements.txt")
    assert joined.declined >= 1
    assert "declined" in joined.render(), "a partial search must say so in the answer, not only in a log"
    assert "\ufffd" not in joined.render(), "replacement characters are a rewritten source, not a source"


def test_a_negative_answer_says_when_content_was_declined(tmp_path):
    root = _repo(tmp_path)
    (root / "svc" / "router.py").write_bytes(b'ROUTES = {"/r1": "svc.a"}\n\xff\n')
    joined = factjoin.module_setting_for_route(root, "/r1", "timeout")
    assert joined.found is False
    assert joined.declined >= 1 and "declined" in joined.render(), (
        "'no file maps this route' is not an exhaustive negative when a file could not be read")


def test_a_truncated_scan_is_not_reported_as_an_exhaustive_negative(tmp_path, monkeypatch):
    """Bounded search: hitting the file bound must change what the negative answer claims about itself."""
    root = _repo(tmp_path)
    for i in range(6):
        (root / f"extra_{i}.py").write_text(f"# filler {i}\n", encoding="utf-8")
    monkeypatch.setattr(factjoin, "MAX_FILES", 3)
    joined = factjoin.module_setting_for_route(root, "/not-there", "timeout")
    assert joined.found is False
    assert joined.truncated is True
    assert "not exhaustive" in joined.note, joined.note
    assert "TRUNCATED" in joined.render()


@requires_posix_permissions
def test_an_unreadable_file_is_counted_separately_from_an_undecodable_one(tmp_path):
    root = _repo(tmp_path)
    locked = root / "svc" / "locked.py"
    locked.write_text("# unreadable\n", encoding="utf-8")
    locked.chmod(0o000)
    try:
        joined = factjoin.declaration_conflicts(root, "requirements.txt")
    finally:
        locked.chmod(0o600)
    assert joined.unreadable >= 1
    assert "unreadable" in joined.render()
    assert joined.declined == 0, "a permission failure is not an encoding failure"


def test_a_secret_in_source_content_is_redacted_on_the_way_out(tmp_path):
    root = _repo(tmp_path)
    (root / "svc" / "a.py").write_text("def handle():\n    return fetch(timeout=0)  # key AKIAIOSFODNN7EXAMPLE\n",
                                       encoding="utf-8")
    rendered = factjoin.module_setting_for_route(root, "/r1", "timeout").render()
    assert "timeout=0" in rendered
    assert "AKIAIOSFODNN7EXAMPLE" not in rendered, "the answer quotes source, so it is redacted like any payload"


def test_the_answer_states_where_it_looked(tmp_path):
    root = _repo(tmp_path)
    rendered = factjoin.declaration_conflicts(root, "requirements.txt").render()
    assert str(root) in rendered, "provenance: a reader must be able to tell which tree answered"
    assert "scan complete" in rendered
