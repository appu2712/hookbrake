"""The agent-facing one-call answers: where/callers/breaks, against a fixture built to punish a single grep."""
from __future__ import annotations

from pathlib import Path

from conftest import same_path, same_paths  # noqa: E402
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
    assert same_path("pkg/core.py", text)
    assert same_path("pkg/legacy.py", text), "the decoy definition is reported too, so the agent can judge it"
    assert got.looked_at > 0


def test_callers_finds_call_sites_across_packages(repo):
    got = agenttools.answer("callers of resolve_target", repo)
    assert got.found
    text = got.render()
    assert same_path("pkg/plugins/a.py", text) and same_path("pkg/plugins/b.py", text)
    assert same_path("tests/test_core.py", text)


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
    (repo / "pkg" / "util.py").write_text((repo / "pkg" / "util.py").read_text(encoding='utf-8') + "\n# touched\n")
    second = agenttools.answer("callers of resolve_target", repo)
    assert "index refreshed" in second.render(), "a changed file must be re-indexed before the answer is given"


def test_a_name_that_is_not_there_is_reported_as_not_found(repo):
    got = agenttools.answer("callers of not_a_real_symbol", repo)
    assert not got.found
    assert "no match" in got.render()


@pytest.fixture()
def wide(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / ".hb-wide"))
    task = bench_multi.task_by_name("wide-dependency-map")
    for rel, content in task.files:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


def test_the_wide_fixture_answers_every_golden_item(wide):
    """The golden answer is built with the fixture, so it cannot drift from it."""
    golden = bench_multi.WIDE_GOLDEN
    breaks = agenttools.answer("what breaks if resolve_target changes", wide).render()
    assert golden["definition"] in breaks or same_path("pkg/core.py", breaks)
    where = agenttools.answer("where is resolve_target defined", wide).render()
    assert golden["definition"] in where
    for rel in golden["re_exports"]:
        assert rel in where or rel in breaks, rel
    for rel in golden["indirect_breaks_without_naming"]:
        assert rel in breaks, f"the file that breaks without naming the symbol is the whole point: {rel}"


def test_the_wide_answer_is_shorter_than_a_grep_and_counts_its_call_sites(wide):
    got = agenttools.answer("what breaks if resolve_target changes", wide)
    text = got.render()
    assert "120 call site(s)" in text, "call sites must be counted, not silently truncated"
    assert len(text) < 2000, "the answer has to be cheaper than the grep it replaces"
