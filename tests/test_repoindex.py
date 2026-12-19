"""Fifth directive, section 9: the Python symbol index and exact source recovery.

The invariant that matters is that the index never serves stale source: every retrieval re-reads the file and compares
its hash with the indexed one, and re-indexes when they differ. The rest is scope: ignored directories, symlinks and
sensitive files stay out, and a parse failure is recorded rather than guessed at.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import repoindex as R  # noqa: E402

MODULE = '''"""A module for the index test."""

import json
from typing import List


def alpha(x: int) -> int:
    """Double it."""
    return x * 2


class Beta:
    """A class."""

    def gamma(self) -> int:
        return 3


async def delta() -> None:
    return None
'''


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hbhome"))
    root = tmp_path / "repo"
    root.mkdir()
    (root / "mod.py").write_text(MODULE, encoding="utf-8")
    (root / "pkg").mkdir()
    (root / "pkg" / "other.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (root / ".git").mkdir()
    (root / ".git" / "hook.py").write_text("def alpha():\n    pass\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.py").write_text("def alpha():\n    pass\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    return root


def test_index_records_files_symbols_and_imports(repo):
    stats = R.index_repo(repo)
    assert stats["indexed"] == 2 and stats["symbols"] >= 5
    names = {s.qualname for s in R.symbols_in(repo, "mod.py")}
    assert {"alpha", "Beta", "Beta.gamma", "delta"} <= names
    assert R.importers_of(repo, "json") == ["mod.py"]


def test_ignored_directories_and_sensitive_files_stay_out(repo):
    R.index_repo(repo)
    paths = {s.path for s in R.definitions(repo, "alpha")}
    assert paths == {"mod.py", "pkg/other.py"}
    assert not any(p.startswith(".git/") or "node_modules" in p for p in paths)


def test_a_symlink_is_not_followed(repo, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("def alpha():\n    return 'outside'\n", encoding="utf-8")
    try:
        os.symlink(outside, repo / "link.py")
    except OSError:
        pytest.skip("symlinks unavailable")
    R.index_repo(repo)
    assert "link.py" not in {s.path for s in R.definitions(repo, "alpha")}


def test_source_recovery_is_exact(repo):
    R.index_repo(repo)
    pairs = R.definition_source(repo, "alpha")
    sym, text = pairs[0]
    assert sym.qualname == "alpha"
    assert text.startswith("def alpha(x: int) -> int:")
    assert text.rstrip().endswith("return x * 2")


def test_a_changed_file_is_never_served_stale(repo):
    R.index_repo(repo)
    (repo / "mod.py").write_text(MODULE.replace("return x * 2", "return x * 3"), encoding="utf-8")
    sym, text = R.definition_source(repo, "alpha")[0]
    assert "return x * 3" in text
    assert "return x * 2" not in text


def test_a_deleted_file_disappears_from_the_index(repo):
    R.index_repo(repo)
    (repo / "pkg" / "other.py").unlink()
    assert {s.path for s in R.definitions(repo, "alpha")} == {"mod.py"}


def test_a_parse_error_is_recorded_not_guessed(repo):
    (repo / "broken.py").write_text("def alpha(:\n", encoding="utf-8")
    stats = R.index_repo(repo)
    assert stats["errors"] == 1
    assert "broken.py" not in {s.path for s in R.definitions(repo, "alpha")}


def test_reindexing_an_unchanged_tree_does_no_work(repo):
    R.index_repo(repo)
    stats = R.index_repo(repo)
    assert stats["indexed"] == 0 and stats["unchanged"] == 2


def test_stats_reports_the_index_location_and_counts(repo):
    R.index_repo(repo)
    st = R.stats(repo)
    assert st["files"] == 2 and st["parsed"] == 2 and st["symbols"] >= 5
    assert st["index"].endswith(".sqlite3")


def test_the_index_lives_outside_the_tree(repo):
    R.index_repo(repo)
    assert not list(repo.rglob("*.sqlite3"))
