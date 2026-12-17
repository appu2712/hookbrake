"""Round-trip tasks whose decisive fact does not exist until the agent acts.

Correction 6 replaced the scripted comparator with a task family in which nothing can be handed to a script in advance.
Each task states, in one sentence, what the model must discover and why a script could not have been given it; a test
asserts the property mechanically wherever the property is mechanical, so the claim is not just prose.

The first task is built: T1, a defect whose second cause is masked by the first. The rest are specified in
docs/ROUNDTRIP-TASK-FAMILY.md and are not yet fixtures.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class AdaptiveTask:
    name: str
    files: Tuple[Tuple[str, str], ...]
    prompt: str
    runner: str
    #: A token that must appear in the first observation, and one that must NOT appear until the first cause is fixed.
    first_observation: str
    masked_until_fixed: str
    #: The intended first fix. It exists so a test can reveal the masked second cause; it is not given to the agent.
    fix: Tuple[Tuple[str, str], ...]
    discoverable: str
    not_handable: str


_CALC = '''"""Arithmetic helpers."""


def divide(a, b):
    """Divide a by b."""
    return a / b


def percent(part, total):
    """Return part as a percentage of total, rounded to the nearest whole number."""
    return int(part * 100 / total)
'''

_TEST_A = '''from app.calc import divide


def test_divide_by_zero_raises():
    try:
        divide(1, 0)
    except ValueError:
        return
    raise AssertionError("divide by zero must raise ValueError")
'''

_TEST_B = '''from app.calc import percent


def test_percent_rounds_up():
    assert percent(5, 800) == 1
'''

T1 = AdaptiveTask(
    name="masked-second-defect",
    files=(
        ("app/__init__.py", ""),
        ("app/calc.py", _CALC),
        ("tests/test_calc.py", _TEST_A + "\n\n" + _TEST_B),
    ),
    prompt="The test suite fails. Fix it so the whole suite passes. Report what you changed and why.",
    runner="python -m pytest -x -q",
    first_observation="test_divide_by_zero_raises",
    masked_until_fixed="test_percent_rounds_up",
    fix=(("app/calc.py", _CALC.replace("    return a / b",
                                       "    if b == 0:\n        raise ValueError('division by zero')\n    return a / b")),),
    discoverable=("that a second, different defect exists behind the first failure, and that it is a rounding error "
                  "rather than another division problem."),
    not_handable=("the second failure does not exist in any artefact until the first is fixed, because the runner stops "
                  "at the first failure, so no script can be written with it in hand."),
)

_HANDLER = '''"""Request handler."""


def dedupe(items):
    """Return the items with duplicates removed, order preserved."""
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def process(items):
    """Deduplicate, then return the count and the first item."""
    unique = dedupe(items)
    return {"count": len(unique), "first": unique[0] if unique else None}
'''

_MEASURE = '''"""Measure the handler on a fixed workload. The number exists only when this runs."""
import random
import time

from app.handler import process

random.seed(20261217)
ITEMS = [f"item-{i % 4000}" for i in range(8000)]

started = time.perf_counter()
result = process(ITEMS)
elapsed_ms = (time.perf_counter() - started) * 1000
print(f"RESULT_MS={elapsed_ms:.1f} COUNT={result['count']}")
'''

T2 = AdaptiveTask(
    name="measure-then-change",
    files=(
        ("app/__init__.py", ""),
        ("app/handler.py", _HANDLER),
        ("bench/measure.py", _MEASURE),
    ),
    prompt=("bench/measure.py reports how long the handler takes on its workload. Make it at least three times faster "
            "without changing what it returns, and tell me the before and after numbers you measured."),
    runner="python bench/measure.py",
    first_observation="RESULT_MS=",
    masked_until_fixed="3x",
    fix=(("app/handler.py", _HANDLER.replace(
        "    out = []\n    for item in items:\n        if item not in out:\n            out.append(item)\n    return out",
        "    return list(dict.fromkeys(items))")),),
    discoverable=("the actual baseline number, and whether the change it writes actually moved it."),
    not_handable=("the baseline does not exist until the harness runs, and the after number depends on code the agent "
                  "has not written yet, so neither can be handed to a script."),
)

TASKS: Tuple[AdaptiveTask, ...] = (T1, T2)


def task_by_name(name: str) -> AdaptiveTask:
    for task in TASKS:
        if task.name == name:
            return task
    raise KeyError(name)
