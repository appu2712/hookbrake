"""Benchmark harness: runs tasks through the wrapper so a run is a legitimate source of session samples.

Two jobs.

**Measure the objective.** Tokens per successful task, with failures included in the cost. A digest that shrinks one
output but causes a retry is a loss, and a harness that counts only successful outputs cannot see that. The unit is
therefore "tokens spent across the whole arm / tasks that succeeded", and a failure's tokens stay in the numerator.

**Produce samples.** A run through the wrapper writes the `pointer_emitted` and `artifact_retrieval` rows the
net-benefit estimator reads, so the harness can build the first sample without waiting for the user to change how he
works.

What this does not do: it does not claim an end-to-end provider saving. The token numbers are local estimates from
characters, and `provider_usage` stays None until a real usage collector is wired into the same run. An arm reports
`provider_usage_tokens=None` rather than a fabricated figure.
"""

from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

CHARS_PER_TOKEN = 4.0


@dataclass(frozen=True)
class Task:
    name: str
    command: Sequence[str]
    # A task "succeeds" when the harness can tell it worked: an expected exit code, or a check on the emitted text.
    expect_exit: int = 0
    expect_substring: Optional[str] = None


@dataclass
class ArmResult:
    arm: str
    tasks: int = 0
    succeeded: int = 0
    failed: int = 0
    chars_emitted: int = 0
    provider_usage_tokens: Optional[int] = None   # None: no collector wired into this arm
    notes: List[str] = field(default_factory=list)
    usage: object = None                          # usage.Usage the collector read, when one is wired in
    reconciliation: object = None                 # reconcile.Report, when a provider side was available

    @property
    def tokens_emitted(self) -> float:
        return self.chars_emitted / CHARS_PER_TOKEN

    @property
    def tokens_per_successful_task(self) -> Optional[float]:
        """None when nothing succeeded: an arm with no successes has no rate, and 0 would be a false claim."""
        if self.succeeded == 0:
            return None
        return self.tokens_emitted / self.succeeded


def run_arm(tasks: Sequence[Task], *, arm: str, wrap: bool, cwd: str, session_prefix: str,
            config=None, runner: Optional[Callable[..., int]] = None,
            usage_collector: Optional[Callable[[], object]] = None,
            provider_usage: Optional[Callable[[], object]] = None,
            session_id: str = "harness") -> ArmResult:
    """Run every task, wrapped or not, and count what the arm cost in total."""
    from . import wrapper as _wrapper

    run = runner or _wrapper.run_wrapped_command
    result = ArmResult(arm=arm)
    for i, task in enumerate(tasks):
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                code = run(list(task.command), session_id=f"{session_prefix}-{i}", cwd=cwd, compact=wrap,
                           config=config)
        except Exception as exc:  # a harness task must never abort the arm
            result.notes.append(f"{task.name}: {type(exc).__name__}: {exc}")
            code = 1
        out = buf.getvalue()
        result.tasks += 1
        result.chars_emitted += len(out)
        ok = (code == task.expect_exit) and (task.expect_substring is None or task.expect_substring in out)
        if ok:
            result.succeeded += 1
        else:
            result.failed += 1

    # The usage side, wired in the same run so a single arm produces both a rate and a reconciliation row. With no
    # collector the arm reports None rather than a fabricated figure, and with no provider surface it says the
    # reconciliation could not be attempted rather than claiming it passed.
    if usage_collector is not None:
        try:
            result.usage = usage_collector()
            result.provider_usage_tokens = getattr(result.usage, "total", None)
        except Exception as exc:
            result.notes.append(f"usage collector failed: {type(exc).__name__}: {exc}")
    if result.usage is not None and provider_usage is not None:
        from .reconcile import reconcile
        try:
            report = reconcile(result.usage, provider_usage(), session_id=session_id,
                               source=f"harness arm {arm}, collector vs provider-reported usage")
            result.reconciliation = report
            if not report.reconciled:
                result.notes.append("reconciliation: " + report.notes)
        except Exception as exc:
            result.notes.append(f"reconciliation failed: {type(exc).__name__}: {exc}")
    elif result.usage is not None:
        result.notes.append("no provider-reported usage surface for this run: reconciliation not attempted")
    return result


def compare(baseline: ArmResult, treatment: ArmResult) -> Dict[str, object]:
    """Baseline against treatment, with the failure counts carried alongside so a cheap arm cannot look good by
    failing more tasks."""
    b = baseline.tokens_per_successful_task
    t = treatment.tokens_per_successful_task
    return {
        "baseline_tokens_per_success": b,
        "treatment_tokens_per_success": t,
        "ratio": (t / b) if (b and t) else None,
        "baseline_failures": baseline.failed,
        "treatment_failures": treatment.failed,
        "tasks": baseline.tasks,
        "comparable": bool(b and t and baseline.tasks == treatment.tasks),
    }
