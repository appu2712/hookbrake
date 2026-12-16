"""The agent-facing one-call answers: where/callers/breaks, against a fixture built to punish a single grep."""
from __future__ import annotations

from pathlib import Path

import pytest

from hookbrake import agenttools, bench_multi


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / ".hb-home"))
    task = bench_multi.task_by_name("multi-repo-orient")
    for rel, content in task.files:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


def test_where_reports_every_definition_and_counts_what_it_looked_at(repo):
    got = agenttools.answer("where is resolve_target defined", repo)
    assert got.found
    assert got.intent == "where"
    text = got.render()
    assert "pkg/core.py" in text
    assert "pkg/legacy.py" in text, "the decoy definition is reported too, so the agent can judge it"
    assert got.looked_at > 0


def test_callers_finds_call_sites_across_packages(repo):
    got = agenttools.answer("callers of resolve_target", repo)
    assert got.found
    text = got.render()
    assert "pkg/plugins/a.py" in text and "pkg/plugins/b.py" in text
    assert "tests/test_core.py" in text


def test_breaks_lists_direct_callers_and_importers(repo):
    got = agenttools.answer("what breaks if resolve_target changes", repo)
    assert got.found
    text = got.render()
    assert "direct:" in text
    assert "imports the defining module" in text


def test_an_unrecognised_question_says_what_it_can_answer(repo):
    got = agenttools.answer("how many lines is the README", repo)
    assert not got.found
    assert "ask one of" in got.render()


def test_an_answer_says_whether_the_index_was_stale(repo):
    first = agenttools.answer("callers of resolve_target", repo)
    assert "index already current" in first.render() or "index refreshed" in first.render()
    (repo / "pkg" / "util.py").write_text((repo / "pkg" / "util.py").read_text() + "\n# touched\n")
    second = agenttools.answer("callers of resolve_target", repo)
    assert "index refreshed" in second.render(), "a changed file must be re-indexed before the answer is given"


def test_a_name_that_is_not_there_is_reported_as_not_found(repo):
    got = agenttools.answer("callers of not_a_real_symbol", repo)
    assert not got.found
    assert "no match" in got.render()
