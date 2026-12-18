"""Sixth directive: repository indexing under concurrent modification, and what the index costs on a real tree.

The failure this guards against is not a slow index. It is a torn retrieval: symbol line ranges from one version of a
file paired with source text from another. That produces a plausible-looking answer that is wrong, which is worse than
an error.
"""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path

import pytest

from hookbrake import repoindex
from conftest import requires_posix_permissions  # noqa: E402


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "home"))
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "mod.py").write_text(
        "def target(value):\n    return value + 1\n\n\nclass Thing:\n    def method(self):\n        return 2\n",
        encoding="utf-8")
    repoindex.index_repo(root, force=True)
    return root


def test_a_file_modified_after_indexing_is_served_current_not_stale(tree):
    path = tree / "pkg" / "mod.py"
    path.write_text("def target(value):\n    return value + 99\n", encoding="utf-8")
    pairs = repoindex.definition_source(tree, "target")
    assert pairs
    _sym, source = pairs[0]
    assert "value + 99" in source, "the index served a stale version"


def test_a_file_deleted_after_indexing_is_not_served(tree):
    (tree / "pkg" / "mod.py").unlink()
    assert repoindex.definitions(tree, "target") == []


def test_a_change_that_cannot_be_repaired_is_refused_rather_than_torn(tree, monkeypatch):
    """If the file keeps changing so the index cannot catch up, the pair is refused instead of mismatched."""
    path = tree / "pkg" / "mod.py"
    path.write_text("def target(value):\n    return value + 5\n", encoding="utf-8")
    monkeypatch.setattr(repoindex, "index_repo", lambda *a, **k: {"indexed": 0})
    with pytest.raises(repoindex.ConcurrentModification):
        repoindex.definition_source(tree, "target")


def test_the_index_waits_for_a_concurrent_writer_rather_than_failing(tree):
    """A writer holding the index for a moment must make the indexer wait, not fail."""
    import sqlite3
    import threading

    idx = repoindex.index_path(tree)
    held = threading.Event()

    def hold_briefly():
        other = sqlite3.connect(str(idx), timeout=10.0)
        try:
            other.execute("BEGIN IMMEDIATE")
            held.set()
            time.sleep(0.4)
            other.rollback()
        finally:
            other.close()

    thread = threading.Thread(target=hold_briefly)
    thread.start()
    held.wait(5)
    started = time.time()
    stats = repoindex.index_repo(tree, force=True)
    elapsed = time.time() - started
    thread.join()
    assert stats["indexed"] >= 1, stats
    assert elapsed >= 0.3, "the indexer did not wait for the writer"


def test_retrieval_never_returns_more_than_the_file_contains(tree):
    pairs = repoindex.definition_source(tree, "Thing")
    assert pairs
    _sym, source = pairs[0]
    assert source.rstrip("\n").splitlines()[0].startswith("class Thing")


@requires_posix_permissions
def test_the_index_file_is_private_to_the_user(tree):
    idx = repoindex.index_path(tree)
    mode = stat.S_IMODE(os.stat(idx).st_mode)
    assert mode & 0o077 == 0, oct(mode)


def test_a_real_tree_indexes_in_bounded_time(tmp_path, monkeypatch):
    """A guard rail, not a benchmark: this repository must index well inside a generous bound."""
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "home2"))
    root = Path(__file__).resolve().parents[1]
    started = time.perf_counter()
    stats = repoindex.index_repo(root, force=True)
    cold = time.perf_counter() - started
    assert stats["indexed"] > 50
    assert cold < 30.0, f"cold index took {cold:.1f}s"
    started = time.perf_counter()
    repoindex.index_repo(root)
    warm = time.perf_counter() - started
    assert warm < 10.0, f"warm re-index took {warm:.1f}s"
