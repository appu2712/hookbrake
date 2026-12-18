"""Sixth directive: artifact integrity, recovery permissions and session isolation, re-verified in the current tree.

These are the three properties a recovery pointer depends on. If any of them is wrong, the pointer either exposes
something it should not or fails to recover something it promised, and both are worse than not compacting at all.
"""

from __future__ import annotations

import os
import stat

import pytest

from hookbrake import artifacts
from conftest import requires_posix_permissions  # noqa: E402


def _store(tmp_path):
    store = tmp_path / "artifacts"
    store.mkdir(parents=True, exist_ok=True)
    return store


def _seed(store, text, *, handle="hb-aaaa1111", session="s1", name="out.log"):
    path = store / name
    path.write_text(text, encoding="utf-8")
    artifacts.index_artifact(store, handle, path, text, session_id=session)
    return path


def test_a_changed_artifact_is_refused_by_hash(tmp_path):
    store = _store(tmp_path)
    path = _seed(store, "original line\n")
    assert "original line" in artifacts.retrieve(store, "hb-aaaa1111", mode="full")
    path.write_text("tampered line\n", encoding="utf-8")
    with pytest.raises(artifacts.ArtifactError, match="hash"):
        artifacts.retrieve(store, "hb-aaaa1111", mode="full")


def test_a_truncated_artifact_is_refused(tmp_path):
    store = _store(tmp_path)
    path = _seed(store, "line one\nline two\nline three\n")
    path.write_text("line one\n", encoding="utf-8")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.retrieve(store, "hb-aaaa1111", mode="full")


@requires_posix_permissions
def test_the_artifact_index_is_private_to_the_user(tmp_path):
    store = _store(tmp_path)
    _seed(store, "content\n")
    index = artifacts.index_path(store)
    mode = stat.S_IMODE(os.stat(index).st_mode)
    assert mode & 0o077 == 0, oct(mode)


def test_the_retrieved_view_does_not_include_a_path_the_model_should_not_see(tmp_path):
    store = _store(tmp_path)
    _seed(store, "content\n")
    view = artifacts.retrieve(store, "hb-aaaa1111", mode="full")
    assert str(tmp_path) not in view


def test_another_sessions_artifact_is_refused_unless_explicitly_allowed(tmp_path):
    store = _store(tmp_path)
    _seed(store, "session one content\n", session="s1")
    with pytest.raises(artifacts.ArtifactError, match="different session"):
        artifacts.retrieve(store, "hb-aaaa1111", mode="full", session_id="s2")
    allowed = artifacts.retrieve(store, "hb-aaaa1111", mode="full", session_id="s2", allow_cross_session=True)
    assert "session one content" in allowed


def test_the_owning_session_can_always_retrieve(tmp_path):
    store = _store(tmp_path)
    _seed(store, "mine\n", session="s1")
    assert "mine" in artifacts.retrieve(store, "hb-aaaa1111", mode="full", session_id="s1")


def test_a_path_outside_the_store_is_refused(tmp_path):
    store = _store(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("not yours\n", encoding="utf-8")
    artifacts.index_artifact(store, "hb-outside", outside, "not yours\n", session_id="s1")
    with pytest.raises(artifacts.ArtifactError, match="outside the artifact store"):
        artifacts.retrieve(store, "hb-outside", mode="full")


def test_a_symlink_out_of_the_store_is_refused(tmp_path):
    store = _store(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("not yours\n", encoding="utf-8")
    link = store / "link.log"
    link.symlink_to(outside)
    artifacts.index_artifact(store, "hb-link", link, "not yours\n", session_id="s1")
    with pytest.raises(artifacts.ArtifactError, match="outside the artifact store"):
        artifacts.retrieve(store, "hb-link", mode="full")


def test_an_unknown_handle_is_an_error_not_an_empty_string(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(artifacts.ArtifactError):
        artifacts.retrieve(store, "hb-nothere", mode="full")
