"""The freeze a live experiment needs, and the drift check that makes it mean something.

Precondition 6: the exact commit, model, host version, task fixtures, configuration, grading rules and comparison
methodology must be frozen before a run. A frozen record that nothing checks is a note; this one is compared against the
world and names what moved.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Mapping, Sequence

from .pilot import Blocked


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Freeze:
    commit: str
    host: str
    host_version: str
    model: str
    model_source: str                       # 'pinned-by-argument' or 'observed'
    fixtures: Mapping[str, str]             # task name -> sha256 of its files
    grading_sha: str                        # sha256 of the grading code
    methodology: str
    tool_inventory: tuple[str, ...] = ()
    notes: str = ""

    def __post_init__(self):
        if not all((self.commit, self.host, self.host_version, self.model, self.grading_sha, self.methodology)):
            raise Blocked("a freeze needs every field; a partial freeze is not a freeze")
        if self.model_source not in ("pinned-by-argument", "observed"):
            raise Blocked("say whether the model was pinned or observed")

    def as_dict(self) -> dict:
        return {"commit": self.commit, "host": self.host, "host_version": self.host_version, "model": self.model,
                "model_source": self.model_source, "fixtures": dict(self.fixtures), "grading_sha": self.grading_sha,
                "methodology": self.methodology, "tool_inventory": list(self.tool_inventory), "notes": self.notes}


def fixture_digest(files: Sequence[tuple[str, str]]) -> str:
    """One digest per task, over its files in a fixed order, so a changed fixture is a changed digest."""
    joined = "\n".join(f"{rel}\x00{content}" for rel, content in sorted(files))
    return _sha(joined)


def capture(*, commit: str, host: str, host_version: str, model: str, model_source: str,
            tasks: Sequence, grading_source: str, methodology: str,
            tool_inventory: Sequence[str] = (), notes: str = "") -> Freeze:
    return Freeze(commit=commit, host=host, host_version=host_version, model=model, model_source=model_source,
                  fixtures={task.name: fixture_digest(task.files) for task in tasks},
                  grading_sha=_sha(grading_source), methodology=methodology,
                  tool_inventory=tuple(sorted(tool_inventory)), notes=notes)


def drift(frozen: Freeze, current: Freeze) -> list:
    """What moved between the frozen record and the world now. Empty means the plan still describes what would run."""
    moved = []
    for name in ("commit", "host", "host_version", "model", "model_source", "grading_sha", "methodology"):
        if getattr(frozen, name) != getattr(current, name):
            moved.append({"field": name, "frozen": getattr(frozen, name), "now": getattr(current, name)})
    for task, digest in frozen.fixtures.items():
        if current.fixtures.get(task) != digest:
            moved.append({"field": f"fixture:{task}", "frozen": digest, "now": current.fixtures.get(task)})
    if frozen.tool_inventory and tuple(frozen.tool_inventory) != tuple(current.tool_inventory):
        moved.append({"field": "tool_inventory", "frozen": len(frozen.tool_inventory),
                      "now": len(current.tool_inventory)})
    return moved


def require_unchanged(frozen: Freeze, current: Freeze) -> None:
    moved = drift(frozen, current)
    if moved:
        raise Blocked(f"freeze drift: {json.dumps(moved)[:400]}")
