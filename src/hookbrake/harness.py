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
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .units import CHARS_PER_TOKEN  # one definition, in units.py


@dataclass(frozen=True)
class ArmSettings:
    """What an arm actually changes in the wrapper, as opposed to what its name claims.

    A feature whose mechanism is always on cannot distinguish two arms, and a feature with no call site cannot be
    measured at all. Both are recorded per arm so a row can never be read as a comparison of something that was never
    switched on.
    """
    wrap: bool
    compact: bool
    redact: bool
    config_overrides: Dict[str, object] = field(default_factory=dict)
    always_on: Tuple[str, ...] = ()
    unwired: Tuple[str, ...] = ()
    module_flags: Dict[str, bool] = field(default_factory=dict)


# Feature name -> how this tree can switch it.
#   a string: the HookBrakeConfig field to set
#   "always-on": the mechanism is in every wrapped arm, so it cannot separate two of them
#   "unwired": no call site in the wrapper's path at this commit, so the feature cannot be measured here
FEATURE_SWITCHES: Dict[str, str] = {
    "compaction-off": "compact",           # the wrapper's compact flag, not a config field
    "compaction": "always-on",
    "candidate-pipeline": "always-on",
    "parsers": "compact_shapes",           # diagnostics candidates are reached through the shape compactor
    "templates": "module:diagnostics.TEMPLATES_ENABLED",  # a mechanism with its own switch, not the shape gate
    "artifact-index": "always-on",         # artifacts_dir is written whenever compaction runs
    "repoindex": "unwired",                # nothing in the wrapper path imports it
    "efficiency": "unwired",               # no switch and no wrapper call site at this commit
    "dedup": "session_dedup",              # on by default; emits nothing until the four host flags are set
}


def settings_for_arm(name: str) -> ArmSettings:
    """The wrapper settings an arm's declared features actually amount to, refusing an unknown arm."""
    if name not in ARMS:
        raise ValueError(f"unknown arm: {name}")
    spec = ARMS[name]
    features = tuple(spec.get("features") or ())
    wrap = bool(spec["wrap"])
    # `inert-hooks` means the machinery is present and every decision passes through, so it does not compact either.
    compact = wrap and name != "inert-hooks" and "compaction-off" not in features
    # `inert-hooks` means every decision passes through, so redaction is off as well as compaction.
    redact = wrap and name != "inert-hooks"
    overrides: Dict[str, object] = {}
    always_on: List[str] = []
    unwired: List[str] = []
    module_flags: Dict[str, bool] = {}
    for feature in features:
        switch = FEATURE_SWITCHES.get(feature, "unwired")
        if switch == "always-on":
            always_on.append(feature)
        elif switch == "unwired":
            unwired.append(feature)
        elif switch == "compact":
            continue
        elif switch.startswith("module:"):
            module_flags[switch[len("module:"):]] = True
        else:
            overrides[switch] = True
    if wrap and "templates" not in features:
        # Every arm that does not declare template factoring runs without it, so the declaring arm is genuinely
        # different rather than differently labelled. The product default stays on; this is the arm's configuration.
        module_flags.setdefault("diagnostics.TEMPLATES_ENABLED", False)
    return ArmSettings(wrap=wrap, compact=compact, redact=redact, config_overrides=overrides,
                       always_on=tuple(always_on), unwired=tuple(unwired), module_flags=module_flags)


def arm_signature(name: str) -> tuple:
    """What an arm actually resolves to. Two arms with the same signature are the same arm, whatever they are called."""
    s = settings_for_arm(name)
    return (s.wrap, s.compact, s.redact, tuple(sorted(s.config_overrides.items())), s.always_on, s.unwired,
            tuple(sorted(s.module_flags.items())))


# Pairs that resolve identically at this commit, with the reason. Declared rather than hidden: an arm that claims to
# differ and does not is the defect the fifth directive's harness correction was about, so the pair is named here and
# `compare` refuses to treat it as a comparison. Removing an entry is only honest once the pair actually differs.
KNOWN_COLLAPSES: Dict[tuple, str] = {
    # Empty at this commit. The one entry was ("diagnostic-engine", "template-factoring"), which both reached the
    # diagnostics path through compact_shapes; template factoring now has its own switch and the pair differs.
}


def collapsed_pairs(arms: Optional[Sequence[str]] = None) -> List[tuple]:
    """Every pair of arms that resolves to the same settings, declared or not."""
    names = list(arms or ARMS)
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if arm_signature(a) == arm_signature(b):
                out.append((a, b))
    return out


def undeclared_collapses(arms: Optional[Sequence[str]] = None) -> List[tuple]:
    """Collapses nobody has written down. A harness with one of these is falsely differentiated."""
    declared = {tuple(sorted(pair)) for pair in KNOWN_COLLAPSES}
    return [p for p in collapsed_pairs(arms) if tuple(sorted(p)) not in declared]


@dataclass(frozen=True)
class Task:
    name: str
    command: Sequence[str]
    # One of TASK_FAMILIES. Defaults to empty so an unlabelled task is visible as unlabelled rather than guessed at.
    family: str = ""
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


def apply_arm_flags(arm: str) -> dict:
    """Set the module-level switches an arm's features name, and return what they were.

    The return value is what lets `run_arm` put them back. Without that, one arm's flags outlive the arm: a test that
    ran an arm with templates off left `diagnostics.TEMPLATES_ENABLED = False` set for every later test in the process,
    and a chained-cause render then came out without its cause. Found by the pre-push gate, which runs the whole suite
    in one process.
    """
    from . import diagnostics

    previous: dict = {}
    if arm not in ARMS:  # an ad-hoc arm name in a test or a runner script sets no flags
        return previous
    for flag, value in settings_for_arm(arm).module_flags.items():
        module_name, _, attr = flag.partition(".")
        if module_name == "diagnostics" and attr == "TEMPLATES_ENABLED":
            previous[flag] = diagnostics.TEMPLATES_ENABLED
            diagnostics.TEMPLATES_ENABLED = bool(value)
    return previous


def restore_arm_flags(previous: dict) -> None:
    """Put the switches back to what they were before the arm ran."""
    from . import diagnostics

    for flag, value in previous.items():
        module_name, _, attr = flag.partition(".")
        if module_name == "diagnostics" and attr == "TEMPLATES_ENABLED":
            diagnostics.TEMPLATES_ENABLED = bool(value)


def run_arm(tasks: Sequence[Task], *, arm: str, wrap: bool, cwd: str, session_prefix: str,
            config=None, runner: Optional[Callable[..., int]] = None,
            usage_collector: Optional[Callable[[], object]] = None,
            provider_usage: Optional[Callable[[], object]] = None,
            session_id: str = "harness", compact: Optional[bool] = None,
            redact: bool = True) -> ArmResult:
    """Run every task, wrapped or not, and count what the arm cost in total."""
    from . import wrapper as _wrapper

    previous_flags = apply_arm_flags(arm)
    try:
        return _run_arm(arm, tasks, wrap, cwd, session_prefix, config, runner, usage_collector, provider_usage,
                        session_id, compact, redact)
    finally:
        restore_arm_flags(previous_flags)


def _run_arm(arm, tasks, wrap, cwd, session_prefix, config, runner, usage_collector, provider_usage,
             session_id, compact, redact):
    from . import wrapper as _wrapper

    run = runner or _wrapper.run_wrapped_command
    result = ArmResult(arm=arm)
    for i, task in enumerate(tasks):
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                code = run(list(task.command), session_id=f"{session_prefix}-{i}", cwd=cwd,
                           compact=wrap if compact is None else compact, redact=redact, config=config)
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
    if baseline.arm in ARMS and treatment.arm in ARMS and arm_signature(baseline.arm) == arm_signature(treatment.arm):
        return {
            "baseline_tokens_per_success": None,
            "treatment_tokens_per_success": None,
            "ratio": None,
            "baseline_failures": baseline.failed,
            "treatment_failures": treatment.failed,
            "tasks": baseline.tasks,
            "comparable": False,
            "reason": (f"{baseline.arm} and {treatment.arm} resolve to the same settings; a ratio between them "
                       "measures nothing"),
        }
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


# ------------------------------------------------------------------ the comparison arms (fifth directive, section 14)

# Every arm the directive names, with what it turns on. `wrap=False` is native execution: the command runs with no
# HookBrake code in the path at all. `inert-hooks` installs the hooks and lets every decision pass through, which
# measures the cost of having the machinery there rather than of what it does.
ARMS: Dict[str, Dict[str, object]] = {
    "native": {"wrap": False, "features": (), "note": "no HookBrake code in the path"},
    "inert-hooks": {"wrap": True, "features": (), "note": "hooks installed, every decision passes through"},
    "wrapper-no-compaction": {"wrap": True, "features": ("compaction-off",), "note": "wrapper, compaction disabled"},
    "hookbrake": {"wrap": True, "features": ("compaction", "candidate-pipeline"), "note": "existing optimisation"},
    "diagnostic-engine": {"wrap": True, "features": ("compaction", "candidate-pipeline", "parsers"),
                          "note": "semantic diagnostic engine"},
    "template-factoring": {"wrap": True, "features": ("compaction", "candidate-pipeline", "templates"),
                           "note": "repeated template factoring"},
    "selective-retrieval": {"wrap": True, "features": ("compaction", "candidate-pipeline", "artifact-index"),
                            "note": "bounded retrieval instead of whole-log reinjection"},
    "repository-intelligence": {"wrap": True, "features": ("compaction", "candidate-pipeline", "repoindex"),
                                "note": "symbol index and exact source recovery"},
    "execution-efficiency": {"wrap": True, "features": ("compaction", "candidate-pipeline", "efficiency"),
                             "note": "execution-efficiency mechanisms"},
    "adaptive": {"wrap": True, "features": ("compaction", "candidate-pipeline", "parsers", "templates",
                                            "artifact-index", "repoindex", "efficiency", "dedup"),
                 "note": "complete adaptive architecture"},
}

# Tasks where optimisation must be declined: a payload that is already minimal, content the agent will re-read, and a
# failure whose detail is the answer. An arm that "saves" tokens on these has broken something, so they are the
# negative controls, and their expected outcome is that the payload is not shrunk.
NEGATIVE_CONTROLS: List[str] = [
    "tiny-output-below-digest-floor",
    "source-read-that-will-be-read-again",
    "failing-assertion-that-is-the-answer",
    "unique-log-with-no-repetition",
]

# The task families the directive names. Each harness run is expected to cover all of them; `missing_task_families`
# reports what a given task list does not cover rather than letting a partial run look complete.
TASK_FAMILIES: List[str] = [
    "debugging", "implementation", "refactoring", "testing", "repository-exploration", "code-review",
    "documentation", "infrastructure", "data-processing", "negative-control",
]


def missing_task_families(tasks: Sequence[Task]) -> List[str]:
    """Families no task in this list covers, so a partial run is reported as partial."""
    covered = {getattr(t, "family", "") for t in tasks}
    return [f for f in TASK_FAMILIES if f not in covered]


def arm_plan(arms: Optional[Sequence[str]] = None) -> List[Dict[str, object]]:
    """The arms to run, with their settings, refusing an unknown name rather than silently running something else."""
    chosen = list(arms or ARMS)
    unknown = [a for a in chosen if a not in ARMS]
    if unknown:
        raise ValueError(f"unknown arm(s): {', '.join(unknown)}")
    return [dict(name=a, **ARMS[a]) for a in chosen]


def interleaved(tasks: Sequence[Task], arms: Sequence[str], repeats: int = 3) -> List[tuple]:
    """A repeat-interleaved schedule: every arm runs once per round, in a rotated order, so drift hits all arms."""
    schedule = []
    names = list(arms)
    for round_index in range(repeats):
        rotated = names[round_index % len(names):] + names[:round_index % len(names)]
        for arm in rotated:
            schedule.append((round_index, arm, list(tasks)))
    return schedule
