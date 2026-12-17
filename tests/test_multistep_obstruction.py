"""A multi-step fixture earns a live run only when it names an obstruction a competent agent cannot sample past.

The last two attempts failed the same way: the native agent's own workflow was better than the fixture assumed. So the
audit is mechanical - a stated one-sentence obstruction, no single file that answers the question, and a certain path
that reads enough volume that sampling is a real risk rather than a rhetorical one.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import agenttools, bench_multi  # noqa: E402
import obstruction_audit as audit  # noqa: E402


def test_exactly_the_fixtures_that_name_an_obstruction_are_ready():
    rows = {row["task"]: row for row in (audit.audit(task) for task in bench_multi.TASKS)}
    ready = {name for name, row in rows.items() if row["ready"]}
    assert ready == {"wide-trace-cause", "lockfile-contradiction"}, ready
    for name, row in rows.items():
        if not row["ready"]:
            assert row["reasons"], f"{name} is not ready but says nothing about why"


def test_a_ready_fixture_really_contains_its_expected_facts():
    for task in bench_multi.TASKS:
        if not audit.audit(task)["ready"]:
            continue
        files = dict(task.files)
        body = "\n".join(files.values())
        for token in task.expect:
            # A fact may be a filename the answer has to name, or text the answer has to quote.
            assert token in body or token in files, f"{task.name}: expected fact {token!r} is not in the fixture"
        assert task.obstruction.endswith(".") and task.obstruction.count(". ") == 0
        assert task.certainty_files and all(rel in files for rel in task.certainty_files)


def test_the_audit_refuses_a_vague_obstruction_and_a_single_file_answer():
    vague = bench_multi.MultiStepTask(
        name="vague", files=(("a.py", "x = 1\n"),), prompt="where is x", expect=("x = 1",),
        obstruction="A grep returns one hit, so this is interesting. It is also arguably hard. And cheap.",
        certainty_files=("a.py",))
    row = audit.audit(vague)
    assert row["ready"] is False
    assert "one sentence" in " ".join(row["reasons"]) or "one file contains every expected fact" in row["reasons"]
    answered = bench_multi.MultiStepTask(
        name="answered", files=(("a.py", "x = 1\n"), ("b.py", "y = 2\n")), prompt="where is x", expect=("x = 1",),
        obstruction="Sampling might miss it.",
        certainty_files=("a.py", "b.py"))
    assert audit.audit(answered)["ready"] is False


def test_materialising_a_fixture_twice_gives_the_same_bytes(tmp_path):
    for name in ("wide-trace-cause", "lockfile-contradiction"):
        task = bench_multi.task_by_name(name)
        digests = []
        for run in (1, 2):
            root = tmp_path / f"{name}-{run}"
            for rel, content in task.files:
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            digests.append(sorted((str(p.relative_to(root)), p.read_bytes()) for p in root.rglob("*") if p.is_file()))
        assert digests[0] == digests[1], f"{name} is not reproducible"


def test_a_local_answer_that_is_found_never_contradicts_the_fixture(tmp_path):
    """The local engine may decline these prompts today; what it must never do is answer one wrongly."""
    import os
    os.environ.setdefault("HOOKBRAKE_HOME", str(tmp_path / "index"))
    for task in bench_multi.TASKS:
        if not audit.audit(task)["ready"]:
            continue
        root = tmp_path / task.name
        for rel, content in task.files:
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        answer = agenttools.answer(task.prompt, root)
        assert answer.found, (task.name, answer.render()[:400])
        assert all(token in answer.render() for token in task.expect), (task.name, answer.render()[:400])
