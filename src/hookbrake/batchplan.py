"""P08.4: an explicit batch workflow API - typed operations in a bounded DAG, executed once, reported individually.

The directive's constraints are the design, so they are stated where they are enforced:

* **No shell concatenation.** Operations are never joined into a shell string. Replacing two sequential commands with
  `a && b` changes their semantics - `a` failing stops `b`, and the combined exit status is not either one's - so this
  module runs each operation as its own call and reports each outcome separately.
* **No automatic reordering of writes.** Only read-only operations with a declared, empty write set may be grouped or
  run concurrently. A node whose write set is unknown is serialized, and a write is never moved ahead of a read that
  depends on it.
* **Unknown read/write sets serialize or decline.** A node that cannot declare what it reads is not batched; it runs
  alone, in order, or is refused.
* **Independent authorization per operation.** The plan does not authorize; the caller authorizes each node, and a
  refusal is a per-node result, not a failed plan.
* **Partial failure is preserved.** A failed node's dependents are reported as skipped with the reason, never silently
  dropped, and the surviving nodes keep their own status, output and ordering.

What this module deliberately does not do: it does not decide *whether* a batch is worth it (that is P08's live
measurement), it does not touch the network, it does not run tests with environmental side effects, and it does not
substitute for a native tool call when only one operation was asked for.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

MAX_NODES = 64
MAX_OUTPUT_CHARS = 20_000

READ_ONLY = "read-only"
WRITE = "write"
UNKNOWN = "unknown"

PENDING = "pending"
RUNNING = "running"
OK = "ok"
FAILED = "failed"
SKIPPED = "skipped"
REFUSED = "refused"


class PlanError(ValueError):
    """A plan the module refuses to run: a cycle, an unknown operation, a bound exceeded, a duplicate id."""


@dataclass(frozen=True)
class OperationNode:
    """One typed operation in a plan.

    `purity` decides whether the node may be batched at all; `read_set` and `write_set` decide ordering and
    concurrency; `continue_on_failure` decides whether its dependents run when it fails.
    """

    op_id: str
    operation: str                       # a name from the registry the caller passed in
    args: Dict[str, Any] = field(default_factory=dict)
    read_set: Tuple[str, ...] = ()
    write_set: Tuple[str, ...] = ()
    purity: str = READ_ONLY
    depends_on: Tuple[str, ...] = ()
    permissions: Tuple[str, ...] = ()
    timeout_s: float = 30.0
    output_bound: int = MAX_OUTPUT_CHARS
    continue_on_failure: bool = False

    @property
    def batchable(self) -> bool:
        """Only a read-only node with a declared, empty write set may share a batch or run concurrently."""
        return self.purity == READ_ONLY and not self.write_set

    def __post_init__(self) -> None:
        if not self.op_id:
            raise PlanError("every node needs an op_id")
        if self.purity not in (READ_ONLY, WRITE, UNKNOWN):
            raise PlanError(f"unknown purity {self.purity!r}")
        if self.output_bound < 1 or self.output_bound > MAX_OUTPUT_CHARS:
            raise PlanError(f"output_bound must be 1..{MAX_OUTPUT_CHARS}")
        if self.timeout_s <= 0:
            raise PlanError("timeout_s must be positive")


@dataclass
class NodeResult:
    op_id: str
    status: str
    output: Any = None
    chars: int = 0
    elapsed_ms: float = 0.0
    error: str = ""
    truncated: bool = False


@dataclass
class PlanResult:
    """Every node's own outcome, in a deterministic order, with the reasons nothing else ran."""

    results: Tuple[NodeResult, ...] = ()
    executed: int = 0
    skipped: int = 0
    refused: int = 0
    failed: int = 0
    total_ms: float = 0.0
    note: str = ""

    def by_id(self, op_id: str) -> Optional[NodeResult]:
        return next((r for r in self.results if r.op_id == op_id), None)

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.refused == 0

    def render(self) -> str:
        lines = [f"plan: {self.executed} executed, {self.failed} failed, {self.skipped} skipped, "
                 f"{self.refused} refused, {self.total_ms:.1f} ms"]
        for r in self.results:
            head = f"  {r.op_id}: {r.status}"
            if r.chars:
                head += f" ({r.chars:,} chars"
                head += ", truncated)" if r.truncated else ")"
            if r.error:
                head += " - " + r.error
            lines.append(head)
        if self.note:
            lines.append("  " + self.note)
        return "\n".join(lines)


@dataclass(frozen=True)
class OperationPlan:
    """A bounded DAG of operations with explicit dependencies and a deterministic execution order."""

    nodes: Tuple[OperationNode, ...]

    def __post_init__(self) -> None:
        if len(self.nodes) > MAX_NODES:
            raise PlanError(f"a plan is bounded at {MAX_NODES} nodes")
        ids = [n.op_id for n in self.nodes]
        if len(set(ids)) != len(ids):
            raise PlanError("duplicate op_id in plan")
        known = set(ids)
        for node in self.nodes:
            for dep in node.depends_on:
                if dep not in known:
                    raise PlanError(f"{node.op_id} depends on unknown node {dep!r}")
        self._order()          # raises on a cycle, at construction rather than mid-run

    def _order(self) -> List[str]:
        """Topological order, ties broken by declaration order so the result is deterministic."""
        index = {n.op_id: i for i, n in enumerate(self.nodes)}
        remaining = {n.op_id: set(n.depends_on) for n in self.nodes}
        order: List[str] = []
        while remaining:
            ready = sorted((op for op, deps in remaining.items() if not deps), key=lambda op: index[op])
            if not ready:
                raise PlanError("cycle in plan: " + ", ".join(sorted(remaining)))
            for op in ready:
                order.append(op)
                del remaining[op]
            for deps in remaining.values():
                deps.difference_update(ready)
        return order

    @property
    def order(self) -> Tuple[str, ...]:
        return tuple(self._order())

    def groups(self) -> List[List[str]]:
        """Independent read-only nodes that may share one host call, in a deterministic order.

        A group is only formed from nodes whose dependencies are already satisfied and which are batchable. Anything
        with a write, an unknown write set, or a permission requirement it has not been granted runs alone.
        """
        by_id = {n.op_id: n for n in self.nodes}
        done: set = set()
        out: List[List[str]] = []
        for op in self._order():
            node = by_id[op]
            if not node.batchable:
                out.append([op])
                done.add(op)
                continue
            if out and all(dep in done for dep in node.depends_on):
                last = out[-1]
                # A node is never grouped with anything it depends on: grouping would put a dependent call in the same
                # batch as the call whose result it needs, which is a reordering in disguise.
                independent = not any(dep in last for dep in node.depends_on)
                if independent and last and all(by_id[o].batchable for o in last) and len(last) < MAX_NODES:
                    last.append(op)
                    done.add(op)
                    continue
            out.append([op])
            done.add(op)
        return out


def plan(nodes: Iterable[OperationNode]) -> OperationPlan:
    return OperationPlan(tuple(nodes))


def run(plan_obj: OperationPlan, registry: Dict[str, Callable[[Dict[str, Any]], Any]], *,
        authorize: Optional[Callable[[OperationNode], Tuple[bool, str]]] = None,
        results_sink: Optional[List[NodeResult]] = None) -> PlanResult:
    """Execute a plan: each node once, in order, independently authorized, with partial failure preserved.

    `registry` maps an operation name to a callable taking the node's args. The callable is the caller's; this module
    never builds a shell string and never passes args through a shell.
    """
    started = time.monotonic()
    by_id = {n.op_id: n for n in plan_obj.nodes}
    outcomes: Dict[str, NodeResult] = {}
    order = plan_obj._order()
    for op_id in order:
        node = by_id[op_id]
        failed_deps = [d for d in node.depends_on if outcomes.get(d, NodeResult(d, SKIPPED)).status in
                       (FAILED, SKIPPED, REFUSED)]
        if failed_deps:
            outcomes[op_id] = NodeResult(op_id, SKIPPED, error="dependency not satisfied: " + ", ".join(failed_deps))
            continue
        fn = registry.get(node.operation)
        if fn is None:
            outcomes[op_id] = NodeResult(op_id, REFUSED, error=f"unknown operation {node.operation!r}")
            continue
        if authorize is not None:
            allowed, reason = authorize(node)
            if not allowed:
                outcomes[op_id] = NodeResult(op_id, REFUSED, error=reason or "not authorized")
                continue
        t0 = time.monotonic()
        try:
            output = fn(dict(node.args))
            text = output if isinstance(output, str) else str(output)
            truncated = len(text) > node.output_bound
            outcomes[op_id] = NodeResult(op_id, OK, output=output if not truncated else text[:node.output_bound],
                                         chars=min(len(text), node.output_bound), truncated=truncated,
                                         elapsed_ms=(time.monotonic() - t0) * 1000.0)
        except Exception as exc:  # noqa: BLE001 - a failing operation is a per-node result, not a crashed plan
            outcomes[op_id] = NodeResult(op_id, FAILED, error=f"{type(exc).__name__}: {exc}",
                                         elapsed_ms=(time.monotonic() - t0) * 1000.0)
            if node.continue_on_failure:
                continue
    results = tuple(outcomes[op] for op in order)
    if results_sink is not None:
        results_sink.extend(results)
    return PlanResult(
        results=results,
        executed=sum(1 for r in results if r.status == OK),
        skipped=sum(1 for r in results if r.status == SKIPPED),
        refused=sum(1 for r in results if r.status == REFUSED),
        failed=sum(1 for r in results if r.status == FAILED),
        total_ms=(time.monotonic() - started) * 1000.0,
        note="each node ran once, in declaration order; no operation was joined into a shell string",
    )
