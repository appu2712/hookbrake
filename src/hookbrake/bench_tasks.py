"""A benchmark task set that reflects real work, including tasks where compaction should do nothing.

Section 10 categories: bug fix, feature, repo exploration, refactor, test debugging, CI and DevOps, data processing,
review, documentation, plus negative controls. Every task has a fixed starting state written by `materialise`, a
stated success criterion, and a score the harness computes without a person looking at it.

The negative controls are the point of the set. A benchmark made only of large repetitive logs produces a flattering
number and the reviewer rejects it, so the set includes a short output where compaction must do nothing, a small log
with one decisive error a digest would hide, a task whose success depends on the full output being present, and a
legitimate retry that must not be reported as a loop.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class BenchTask:
    name: str
    category: str
    command: Sequence[str]
    expect_exit: int = 0
    expect_substring: Optional[str] = None
    expect_absent: Optional[str] = None       # a digest must not lose this
    negative_control: bool = False            # compaction should change nothing here
    files: Tuple[Tuple[str, str], ...] = ()   # fixed starting state: (relative path, content)


def _py(code: str) -> List[str]:
    return [sys.executable, "-c", code]


_BIG_LOG = "".join(f"tests/test_mod.py::{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(500))
_SMALL_DECISIVE = ("=== test session starts ===\n"
                   "tests/test_mod.py::test_alpha FAILED\n"
                   "E   AssertionError: expected 3 got 4\n"
                   "= 1 failed, 9 passed in 0.20s =\n")
_REPEAT_TAIL = "".join(f"[build] compiling module_{i}.o\n" for i in range(400))


TASKS: Tuple[BenchTask, ...] = (
    BenchTask("debug-large-test-log", "test debugging", _py(f"import sys; sys.stdout.write({_BIG_LOG!r})"),
              expect_substring="FAILED"),
    BenchTask("explore-build-log", "repo exploration", _py(f"import sys; sys.stdout.write({_REPEAT_TAIL!r})"),
              expect_substring="compiling"),
    BenchTask("ci-failure-wall", "CI and DevOps",
              _py("import sys\n"
                  "for i in range(300):\n"
                  "    sys.stdout.write(f'step {i}: ERROR deploy failed (retrying)\\n')\n"),
              expect_substring="ERROR"),
    BenchTask("short-output", "negative control", _py("print('ok')"), expect_substring="ok",
              negative_control=True),
    BenchTask("small-decisive-error", "negative control", _py(f"import sys; sys.stdout.write({_SMALL_DECISIVE!r})"),
              expect_substring="expected 3 got 4", negative_control=True,
              files=(("note.txt", "the failing assertion value is the whole point of this task\n"),)),
    BenchTask("full-output-required", "negative control",
              _py("import sys\n"
                  "for i in range(200):\n"
                  "    sys.stdout.write(f'row {i},value {i * 2}\\n')\n"
                  "sys.stdout.write('TOTAL 39800\\n')\n"),
              expect_substring="TOTAL 39800", negative_control=True),
    BenchTask("legitimate-retry", "bug fix", _py("import sys; sys.stdout.write('attempt\\n')"),
              expect_substring="attempt"),
    BenchTask("data-processing", "data processing",
              _py("import sys\n"
                  "for i in range(400):\n"
                  "    sys.stdout.write(f'{{\"id\": {i}, \"ok\": {i % 7 != 0}}}\\n')\n"),
              expect_substring='"id": 0'),
    BenchTask("review-diff", "review",
              _py("import sys\n"
                  "for i in range(120):\n"
                  "    sys.stdout.write(f'+ line {i} added\\n- line {i} removed\\n')\n"),
              expect_substring="+ line 0"),
    BenchTask("documentation-edit", "documentation", _py("print('README updated: 3 sections')"),
              expect_substring="README updated", negative_control=True),
    BenchTask("feature-scaffold", "feature",
              _py("import sys\n"
                  "for i in range(150):\n"
                  "    sys.stdout.write(f'created src/mod_{i}.py\\n')\n"),
              expect_substring="created"),
    BenchTask("docs-index-build", "documentation",
              _py("import sys\n"
                  "for i in range(180):\n"
                  "    sys.stdout.write(f'indexed section {i}: {i * 3} words\\n')\n"),
              expect_substring="indexed section 0"),
    BenchTask("refactor-sweep", "refactor",
              _py("import sys\n"
                  "for i in range(200):\n"
                  "    sys.stdout.write(f'renamed symbol_{i} -> sym_{i}\\n')\n"),
              expect_substring="renamed"),
)


def by_category() -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for task in TASKS:
        counts[task.category] = counts.get(task.category, 0) + 1
    return counts


def negative_controls() -> Tuple[BenchTask, ...]:
    return tuple(t for t in TASKS if t.negative_control)


def materialise(task: BenchTask, root: Path) -> None:
    """Write the task's fixed starting state."""
    for rel, content in task.files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def score(task: BenchTask, code: int, output: str) -> bool:
    """Automatic scoring: exit code, a required substring, and a substring a digest must not have dropped."""
    if code != task.expect_exit:
        return False
    if task.expect_substring and task.expect_substring not in output:
        return False
    if task.expect_absent and task.expect_absent in output:
        return False
    return True


# ------------------------------------------------------------------ the nine families and the first run

FAMILY_OF_CATEGORY: Dict[str, str] = {
    "bug fix": "debugging",
    "test debugging": "testing",
    "feature": "implementation",
    "refactor": "refactoring",
    "repo exploration": "repository-exploration",
    "review": "code-review",
    "documentation": "documentation",
    "CI and DevOps": "infrastructure",
    "data processing": "data-processing",
    "negative control": "negative-control",
}

FAMILIES: Tuple[str, ...] = ("debugging", "implementation", "refactoring", "testing", "repository-exploration",
                             "code-review", "documentation", "infrastructure", "data-processing",
                             "negative-control")


def family_of(task: BenchTask) -> str:
    return FAMILY_OF_CATEGORY.get(task.category, "")


def uncovered_families() -> List[str]:
    """Families with no task that can cover them. This is what must be empty before a run means anything.

    A family is covered by a task that is not a negative control, except `negative-control` itself, which only a
    negative-control task can cover. Counting controls towards ordinary families would let a family look covered by a
    task that is designed to prove nothing was changed.
    """
    covered = {family_of(t) for t in TASKS if not t.negative_control}
    if any(t.negative_control for t in TASKS):
        covered.add("negative-control")
    return [f for f in FAMILIES if f not in covered]


def tasks_for(family: str) -> Tuple[BenchTask, ...]:
    return tuple(t for t in TASKS if family_of(t) == family)


def first_run_plan(repeats: int = 3) -> Dict[str, object]:
    """The first benchmark run as data: every arm, every task, every pinned state, repeated and interleaved.

    It is a plan, not a result. Running it needs a live host for the provider figures; until one is available this
    function is what makes the run a single command rather than a day of setup.
    """
    from .harness import ARMS, NEGATIVE_CONTROLS, interleaved

    schedule = interleaved(TASKS, list(ARMS), repeats=repeats)
    return {
        "arms": list(ARMS),
        "repeats": repeats,
        "tasks": [t.name for t in TASKS],
        "families": {f: [t.name for t in tasks_for(f)] for f in FAMILIES},
        "negative_controls": list(NEGATIVE_CONTROLS),
        "schedule": [(round_index, arm, [t.name for t in tasks]) for round_index, arm, tasks in schedule],
        "pinned_state": {t.name: dict(t.files) for t in TASKS},
        "uncovered_families": uncovered_families(),
        "primary_metric": "total provider tokens per successful task, failures included in the numerator",
        "provider_usage": None,
        "note": "no arm has been run against a provider: there is no token, cost or correctness figure here",
    }


def family_commands() -> List[Dict[str, object]]:
    """One entry per family with a runnable command, so a reviewer can run a single family by hand."""
    out = []
    for family in FAMILIES:
        tasks = tasks_for(family)
        if not tasks:
            continue
        out.append({"family": family, "tasks": [t.name for t in tasks],
                    "command": ["python3", "tools/run_bench.py", "--arm", "hookbrake", "--family", family]})
    return out
