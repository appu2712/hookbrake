"""Dependency edges, invalidation and freshness on the fixture repo."""
from __future__ import annotations

import pytest

from hookbrake import bench_multi, deps
from conftest import same_path, same_paths  # noqa: E402


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / ".hb-home"))
    task = bench_multi.task_by_name("multi-dependency")
    for rel, content in task.files:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


def test_a_fresh_index_reports_no_stale_files(repo):
    indexed, stale, _ = deps.freshness(repo)
    assert indexed > 0
    assert stale == 0


def test_editing_a_file_makes_it_stale_until_refreshed(repo):
    (repo / "lib" / "sign.py").write_text("def sign(payload, key, algo):\n    return (payload, key, algo)\n")
    assert same_paths("lib/sign.py", deps.stale_files(repo))
    deps.refresh(repo)
    assert deps.stale_files(repo) == []


def test_dependents_of_finds_the_files_that_import_a_module(repo):
    got = deps.dependents_of(repo, "lib/sign.py")
    assert same_paths("lib/api.py", got)
    assert same_paths("svc/worker.py", got)


def test_dependents_are_transitive_so_an_indirect_caller_is_included(repo):
    got = deps.dependents_of(repo, "lib/sign.py", depth=3)
    # svc/batch.py imports lib.api, which imports lib.sign: it breaks without naming sign
    assert same_paths("svc/batch.py", got)


def test_dependencies_of_a_file_include_what_it_imports(repo):
    got = deps.dependencies(repo, "lib/api.py")
    assert same_paths("lib/sign.py", got)
