"""The two joins the ready multi-step fixtures need, answered deterministically from the tree.

Each join is checked against a fixture whose expected facts are known, for determinism, for refusal on unusable input,
and for leaving the tree untouched. The last test is the one that matters for the directive: the fixtures that passed
the obstruction audit can now be answered locally, in one call, with every expected fact present.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import agenttools, bench_multi, factjoin  # noqa: E402
import obstruction_audit as audit  # noqa: E402


def materialise(task: bench_multi.MultiStepTask, root: Path) -> Path:
    for rel, content in task.files:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            h.update(str(path.relative_to(root)).encode())
            h.update(path.read_bytes())
    return h.hexdigest()


@pytest.fixture
def trace_repo(tmp_path):
    return materialise(bench_multi.task_by_name("wide-trace-cause"), tmp_path / "trace")


@pytest.fixture
def lock_repo(tmp_path):
    return materialise(bench_multi.task_by_name("lockfile-contradiction"), tmp_path / "lock")


def test_route_setting_join_names_module_line_and_trace(trace_repo):
    joined = factjoin.module_setting_for_route(trace_repo, "/r17", "timeout")
    rendered = joined.render()
    assert joined.found
    assert "svc/m017.py:8" in rendered and "timeout=0" in rendered
    assert "svc/router.py" in rendered and "test_fetch_uses_default_timeout" in rendered
    assert joined.looked_at >= 40


def test_route_setting_join_refuses_a_route_it_cannot_map(trace_repo):
    joined = factjoin.module_setting_for_route(trace_repo, "/r99", "timeout")
    assert not joined.found and "no file maps" in joined.note
    assert not factjoin.module_setting_for_route(trace_repo, "r17", "timeout").found
    assert not factjoin.module_setting_for_route(trace_repo, "/r17", "not an identifier").found


def test_lockfile_join_finds_the_contradiction_and_its_declaration(lock_repo):
    joined = factjoin.lockfile_conflict(lock_repo, "requirements.txt", "requests")
    rendered = joined.render()
    assert joined.found
    assert "services/s023/lock.txt:31: requests==2.28.0" in rendered
    assert "declared requests==2.31.0 in requirements.txt" in rendered
    assert joined.looked_at >= 100


def test_lockfile_join_is_honest_when_nothing_contradicts(tmp_path):
    (tmp_path / "requirements.txt").write_text("requests==2.31.0\n")
    (tmp_path / "a.lock.txt").write_text("requests==2.31.0\n")
    joined = factjoin.lockfile_conflict(tmp_path, "requirements.txt", "requests")
    assert not joined.found and "no lockfile under this root pins" in "\n".join(joined.lines)
    assert not factjoin.lockfile_conflict(tmp_path, "missing.txt", "requests").found
    (tmp_path / "requirements.txt").write_text("flask==3.0.0\n")
    assert not factjoin.lockfile_conflict(tmp_path, "requirements.txt", "requests").found


def test_both_joins_are_deterministic_and_leave_the_tree_untouched(trace_repo, lock_repo):
    before = (tree_digest(trace_repo), tree_digest(lock_repo))
    first = factjoin.module_setting_for_route(trace_repo, "/r17", "timeout").render()
    second = factjoin.module_setting_for_route(trace_repo, "/r17", "timeout").render()
    assert first == second
    assert factjoin.lockfile_conflict(lock_repo, "requirements.txt", "requests").render() == \
        factjoin.lockfile_conflict(lock_repo, "requirements.txt", "requests").render()
    assert (tree_digest(trace_repo), tree_digest(lock_repo)) == before


def test_the_ready_fixtures_are_now_answered_locally_in_one_call(trace_repo, lock_repo, monkeypatch, tmp_path):
    """This is the directive's item 4 precondition: the eligible fixtures must be answerable locally, or say why not."""
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "index"))
    for task, root in ((bench_multi.task_by_name("wide-trace-cause"), trace_repo),
                       (bench_multi.task_by_name("lockfile-contradiction"), lock_repo)):
        assert audit.audit(task)["ready"], task.name
        answer = agenttools.answer(task.prompt, root)
        assert answer.found, (task.name, answer.render()[:300])
        assert all(token in answer.render() for token in task.expect), (task.name, answer.render()[:300])
        assert len(answer.render()) < 2_000, "a local answer must stay small to be worth a round trip"
