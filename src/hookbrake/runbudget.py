"""Both authorisation caps, enforced mechanically, with every run counting against them.

The supervisor's item 7: enforce the authorised run count and the token budget together, and count void runs, diagnostic
runs and failed attempts against both. Neither cap overrides the other. The reason is in this programme's own history -
stage 2 ran 35 runs against an authorisation of 20 and W2 ran 38 against 30, each time inside the token cap, and each
time discovered afterwards by counting run files by hand.

So the caps live in a file, every run goes through `record`, and `can_start` refuses before a run rather than accounting
for it after.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional

from .canary_guards import Guard

#: Every kind of run that counts. A void run, a diagnostic run and a failed attempt each consumed authorisation.
RUN_KINDS = ("valid", "void", "diagnostic", "failed")


@dataclass
class RunBudget:
    """One authorised stage: a run count, a token budget, and what has been spent against both."""

    name: str
    max_runs: int
    max_tokens: int
    runs_used: int = 0
    tokens_used: int = 0
    by_kind: Dict[str, int] = field(default_factory=dict)
    history: List[Dict[str, object]] = field(default_factory=list)

    def can_start(self, estimated_tokens: int = 0) -> Guard:
        """May another run start? Both caps are checked; the first one that would be exceeded refuses."""
        if self.runs_used + 1 > self.max_runs:
            return Guard(False, f"BLOCKED: {self.name} has used {self.runs_used} of {self.max_runs} authorised runs")
        if self.tokens_used + max(0, estimated_tokens) > self.max_tokens:
            return Guard(False, f"BLOCKED: {self.name} would pass its token budget "
                                f"({self.tokens_used:,} used + {estimated_tokens:,} estimated > {self.max_tokens:,})")
        return Guard(True, f"{self.name}: run {self.runs_used + 1} of {self.max_runs}, "
                           f"{self.tokens_used:,} of {self.max_tokens:,} tokens used")

    def record(self, tokens: int, kind: str = "valid", note: str = "") -> None:
        """Count a run that has happened. Every kind counts, including void and failed."""
        if kind not in RUN_KINDS:
            raise ValueError(f"unknown run kind {kind!r}; expected one of {RUN_KINDS}")
        self.runs_used += 1
        self.tokens_used += max(0, int(tokens or 0))
        self.by_kind[kind] = self.by_kind.get(kind, 0) + 1
        self.history.append({"kind": kind, "tokens": int(tokens or 0), "note": note})

    def exhausted(self) -> Optional[str]:
        if self.runs_used >= self.max_runs:
            return "run count"
        if self.tokens_used >= self.max_tokens:
            return "token budget"
        return None

    def summary(self) -> Dict[str, object]:
        return {"name": self.name, "runs_used": self.runs_used, "max_runs": self.max_runs,
                "tokens_used": self.tokens_used, "max_tokens": self.max_tokens,
                "by_kind": dict(self.by_kind), "exhausted": self.exhausted()}

    def save(self, path: "str | Path") -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: "str | Path") -> "RunBudget":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(**data)
