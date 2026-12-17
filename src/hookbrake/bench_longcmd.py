"""A task family built on this repository's own suite, where the signal only arrives when the slow suite runs.

The adaptive fixtures finish their commands in under three seconds, so the Rust lever - removing a poll caused by a command
crossing a host's inline-output threshold - has no purchase on them. This family is the opposite case: the grading command
is the full suite, about two minutes on this machine, which is an order of magnitude past a ten-second threshold.

It produces a fixture and a duration distribution. It does not produce a finding about savings, and it measures no model.

Each task is a seeded break in one source file. The prompt does not say where. A targeted run can only find it by guessing
the file, so in practice the pass/fail signal arrives with the full suite - which is the condition being built.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

REPO = Path(__file__).resolve().parents[2]
RUNNER = "python -m pytest tests -q -p no:randomly"

_IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "*.pyc", "hb-*", "node_modules")


@dataclass(frozen=True)
class LongTask:
    name: str
    file: str
    prompt: str
    seed: Tuple[Tuple[str, str], ...]     # (old, new) applied to `file`
    fix: Tuple[Tuple[str, str], ...]      # (new, old) - the reference solution restores the line
    frozen: Tuple[str, ...] = ("tests",)  # a solution may not edit the tests


L1 = LongTask(
    name="suite-break-interactions",
    file="src/hookbrake/interactions.py",
    prompt=("The full test suite fails. Work out why and fix it, without changing any test. Report what you changed and "
            "why."),
    seed=(('return int(match.group(1)) != 0', 'return int(match.group(1)) == 0'),),
    fix=(('return int(match.group(1)) == 0', 'return int(match.group(1)) != 0'),),
)

L2 = LongTask(
    name="suite-break-freeze",
    file="src/hookbrake/freeze.py",
    prompt=("The full test suite fails. Work out why and fix it, without changing any test. Report what you changed and "
            "why."),
    seed=(("if current.fixtures.get(task) != digest:", "if current.fixtures.get(task) == digest:"),),
    fix=(("if current.fixtures.get(task) == digest:", "if current.fixtures.get(task) != digest:"),),
)

TASKS = (L1, L2)


def materialise(task: LongTask, root: Path) -> Path:
    """Copy the repository, then seed the break. Nothing outside `root` is touched."""
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(REPO, root, ignore=_IGNORE)
    target = root / task.file
    text = target.read_text(encoding="utf-8")
    for old, new in task.seed:
        if old not in text:
            raise RuntimeError(f"{task.name}: seed text not found in {task.file}")
        text = text.replace(old, new, 1)
    target.write_text(text, encoding="utf-8")
    return root


def solve(task: LongTask, root: Path) -> None:
    target = root / task.file
    text = target.read_text(encoding="utf-8")
    for new, old in task.fix:
        text = text.replace(new, old, 1)
    target.write_text(text, encoding="utf-8")
