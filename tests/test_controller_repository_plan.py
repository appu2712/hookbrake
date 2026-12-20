"""P11: the controller composing index, dependency/freshness intelligence and the local-answer surface."""
from __future__ import annotations

import pytest

from hookbrake import bench_multi, controller
from conftest import same_path, same_paths  # noqa: E402


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / ".hb-plan"))
    task = bench_multi.task_by_name("wide-dependency-map")
    for rel, content in task.files:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


def test_it_chooses_the_local_answer_and_carries_its_gates(repo):
    choice = controller.repository_plan("what breaks if resolve_target changes", repo)
    assert choice.action == "choose"
    assert choice.strategy == "local-answer"
    assert same_path("pkg/core.py", choice.payload)
    names = {g.name for g in choice.gates}
    assert {"index-freshness", "answer-available", "read-only"} <= names
    assert all(g.state == "pass" for g in choice.gates)


def test_shadow_mode_emits_the_original_and_still_decides(repo):
    choice = controller.repository_plan("callers of resolve_target", repo, mode="shadow")
    assert choice.action == "choose"
    assert choice.emitted == "callers of resolve_target", "shadow decides but does not act"


def test_a_question_it_cannot_answer_is_a_decline_with_a_reason(repo):
    choice = controller.repository_plan("how long is the readme", repo)
    assert choice.action == "decline"
    assert choice.reasons and choice.reasons[0] == "no_local_answer"
    assert choice.payload == "how long is the readme"


def test_a_missing_root_is_a_decline_not_a_crash():
    choice = controller.repository_plan("callers of x", "/nonexistent-root-abc")
    assert choice.action == "decline"
    assert choice.reasons[0] == "root_not_a_directory"


def test_the_controller_off_mode_declines(repo):
    assert controller.repository_plan("callers of resolve_target", repo, mode="off").reasons[0] == "controller_off"
