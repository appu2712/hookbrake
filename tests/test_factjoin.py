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
from conftest import same_path, same_paths  # noqa: E402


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
    assert same_path("svc/router.py", rendered) and "test_fetch_uses_default_timeout" in rendered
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
    assert "services/s023/lock.txt:31: requests==2.28.0" in rendered.replace("\\", "/")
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


def test_the_natural_prompts_are_the_primary_form_and_do_not_hand_over_the_answer(trace_repo, lock_repo, monkeypatch,
                                                                                  tmp_path):
    """A fixture prompt must not contain the fact the engine is supposed to derive.

    Naming the route, the module or the package inside the question would measure whether the tool can be prompted
    correctly rather than whether it removes a round trip. This test is the guard against that.
    """
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "index"))
    trace = bench_multi.task_by_name("wide-trace-cause")
    lock = bench_multi.task_by_name("lockfile-contradiction")
    assert "/r17" not in trace.prompt and "svc/" not in trace.prompt and "test_fetch" not in trace.prompt
    assert "requests" not in lock.prompt and "s023" not in lock.prompt
    answers = {}
    for task, root in ((trace, trace_repo), (lock, lock_repo)):
        assert audit.audit(task)["ready"], task.name
        answer = agenttools.answer(task.prompt, root)
        answers[task.name] = answer
        assert answer.found, (task.name, answer.render()[:300])
        assert all(token in answer.render() for token in task.expect), (task.name, answer.render()[:300])
        assert len(answer.render()) < 2_000, "a local answer must stay small to be worth a round trip"
    assert answers["wide-trace-cause"].intent == "symptom-route"
    assert answers["lockfile-contradiction"].intent == "declaration-conflict"


def test_the_assisted_forms_still_work_and_are_labelled_differently(trace_repo, lock_repo, monkeypatch, tmp_path):
    """Given the route or the package, the engine answers under a different intent name, so the two are never confused."""
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "index"))
    assisted_route = agenttools.answer("Which module sets the timeout for route /r17?", trace_repo)
    assisted_pin = agenttools.answer("Which lockfile contradicts requirements.txt for requests?", lock_repo)
    assert assisted_route.found and assisted_route.intent == "route-setting"
    assert assisted_pin.found and assisted_pin.intent == "lockfile-conflict"


def test_a_symptom_on_two_routes_is_refused_rather_than_guessed(tmp_path):
    (tmp_path / "traces").mkdir()
    (tmp_path / "traces" / "run.log").write_text(
        'route=/r1 status=500 error="upstream timeout after 0s"\n'
        'route=/r2 status=500 error="upstream timeout after 0s"\n')
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "router.py").write_text('ROUTES = {"/r1": "svc.a", "/r2": "svc.b"}\n')
    joined = factjoin.route_from_symptom(tmp_path, "upstream timeout after 0s", "timeout")
    assert not joined.found
    assert "2 routes carry this symptom" in joined.note
    assert "the caller must choose" in joined.note
    assert not factjoin.route_from_symptom(tmp_path, "no such symptom anywhere", "timeout").found



def test_module_resolution_compares_the_posix_form_of_a_path():
    """The candidates are built with "/" and a native Windows path uses "\\".

    Comparing `str(path.relative_to(root))` against the candidates meant no module ever resolved on Windows: every route
    answered "no file maps this to a module" for a repository where the mapping exists. A guard, because the defect is
    invisible on a POSIX machine - str() and as_posix() are the same string there.
    """
    source = (ROOT / "src" / "hookbrake" / "factjoin.py").read_text(encoding="utf-8")
    assert 'p.relative_to(root).as_posix() in _module_candidates(module)' in source
    assert 'str(p.relative_to(root)) in _module_candidates' not in source
