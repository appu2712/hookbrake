"""P08.6: the batch plan's tests - the refusals matter more than the happy path.

Every row here is a constraint from 08.4 rather than a feature: no shell concatenation, no automatic reordering of
writes, unknown write sets serialized, independent authorization, partial failure preserved, deterministic order, a
cycle rejected at construction, and each operation executed exactly once.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import batchplan as bp  # noqa: E402


def _node(op_id, operation="echo", args=None, **kw):
    return bp.OperationNode(op_id=op_id, operation=operation, args=args or {}, **kw)


def test_a_cycle_is_rejected_at_construction_not_mid_run():
    with pytest.raises(bp.PlanError) as exc:
        bp.plan([_node("a", depends_on=("b",)), _node("b", depends_on=("a",))])
    assert "cycle" in str(exc.value)


def test_a_duplicate_id_and_an_unknown_dependency_are_rejected():
    with pytest.raises(bp.PlanError):
        bp.plan([_node("a"), _node("a")])
    with pytest.raises(bp.PlanError):
        bp.plan([_node("a", depends_on=("nope",))])


def test_the_bounds_are_enforced():
    with pytest.raises(bp.PlanError):
        bp.plan([_node(f"n{i}") for i in range(bp.MAX_NODES + 1)])
    with pytest.raises(bp.PlanError):
        _node("a", output_bound=0)
    with pytest.raises(bp.PlanError):
        _node("a", purity="sideways")


def test_execution_order_is_declaration_order_for_independent_nodes():
    p = bp.plan([_node("b"), _node("a"), _node("c")])
    assert p.order == ("b", "a", "c"), "ties are broken by declaration order, so the result is deterministic"


def test_dependencies_run_before_their_dependents():
    p = bp.plan([_node("second", depends_on=("first",)), _node("first")])
    assert p.order == ("first", "second")


def test_a_failed_node_skips_its_dependents_with_the_reason_and_keeps_the_rest():
    calls = []

    def boom(_args):
        calls.append("boom")
        raise RuntimeError("no")

    def ok(args):
        calls.append(args.get("which"))
        return "fine"

    p = bp.plan([_node("a", "boom"), _node("b", "ok", {"which": "b"}, depends_on=("a",)), _node("c", "ok", {"which": "c"})])
    out = bp.run(p, {"boom": boom, "ok": ok})
    assert out.by_id("a").status == bp.FAILED and "RuntimeError" in out.by_id("a").error
    assert out.by_id("b").status == bp.SKIPPED and "dependency not satisfied" in out.by_id("b").error
    assert out.by_id("c").status == bp.OK
    assert out.failed == 1 and out.skipped == 1 and out.executed == 1
    assert calls == ["boom", "c"], "the skipped node never ran"


def test_each_operation_runs_exactly_once():
    seen = []
    p = bp.plan([_node("a"), _node("b", depends_on=("a",)), _node("c", depends_on=("a",))])
    bp.run(p, {"echo": lambda args: seen.append("x") or "ok"})
    assert seen == ["x", "x", "x"]


def test_authorization_is_per_node_and_a_refusal_does_not_fail_the_plan():
    p = bp.plan([_node("allowed"), _node("denied")])

    def authorize(node):
        return (node.op_id != "denied", "no permission for this node" if node.op_id == "denied" else "")

    out = bp.run(p, {"echo": lambda args: "ok"}, authorize=authorize)
    assert out.by_id("allowed").status == bp.OK
    assert out.by_id("denied").status == bp.REFUSED and "no permission" in out.by_id("denied").error
    assert out.executed == 1 and out.refused == 1


def test_an_unknown_operation_is_refused_rather_than_guessed():
    out = bp.run(bp.plan([_node("a", "not_registered")]), {})
    assert out.by_id("a").status == bp.REFUSED and "unknown operation" in out.by_id("a").error


def test_output_is_bounded_and_the_truncation_is_reported():
    out = bp.run(bp.plan([_node("a", output_bound=5)]), {"echo": lambda args: "0123456789"})
    assert out.by_id("a").chars == 5 and out.by_id("a").truncated is True


def test_only_read_only_nodes_with_an_empty_write_set_share_a_group():
    p = bp.plan([
        _node("r1"),
        _node("r2"),
        _node("w1", purity=bp.WRITE, write_set=("file.txt",)),
        _node("u1", purity=bp.UNKNOWN),
        _node("r3"),
    ])
    groups = p.groups()
    assert ["r1", "r2"] in groups, "two independent reads may share a batch"
    assert ["w1"] in groups and ["u1"] in groups, "a write and an unknown purity run alone"
    assert all(g != ["r2", "w1"] for g in groups), "a write is never grouped with a read"


def test_a_node_that_depends_on_another_is_not_grouped_ahead_of_it():
    p = bp.plan([_node("a"), _node("b", depends_on=("a",))])
    assert p.groups() == [["a"], ["b"]]


def test_the_plan_never_builds_a_shell_string():
    """By construction: the module imports no shell and joins nothing into a command."""
    source = (ROOT / "src" / "hookbrake" / "batchplan.py").read_text(encoding="utf-8")
    for forbidden in ("subprocess", "os.system", "shell=True", "popen", "shlex"):
        assert forbidden not in source, f"batchplan must not reach a shell: found {forbidden}"


def test_a_plan_of_one_is_not_a_batch():
    """The directive's rule: one operation asked for is one call, and this module does not dress it as a batch."""
    p = bp.plan([_node("only")])
    assert p.groups() == [["only"]]
    out = bp.run(p, {"echo": lambda args: "ok"})
    assert out.executed == 1 and out.ok


def test_the_rendered_result_shows_every_node_status():
    p = bp.plan([_node("a"), _node("b", "boom")])

    def boom(_args):
        raise ValueError("bad")

    rendered = bp.run(p, {"echo": lambda args: "ok", "boom": boom}).render()
    assert "a: ok" in rendered and "b: failed" in rendered and "ValueError" in rendered
    assert "no operation was joined into a shell string" in rendered
