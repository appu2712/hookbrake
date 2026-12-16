"""The two invariants a live canary run must satisfy before it counts, learned from a set that was void.

Stage 2 of the P13 canary spent 592,771 tokens comparing native with native, because the host silently did not load the
project hook (Codex needs `--trust`), and the harness could not tell. A second set spent another 222,497 measuring the
hook's own invocation output rather than the task's. Both were findable at run one and neither was checked.

So they are checks now, not habits:

* `hook_loaded` - the run's event stream must show the hook executing. Absence is a failed canary, not a quiet arm.
* `task_output` - the tool output under comparison is the one whose command is the task's command. A command that is the
  hook's own invocation is refused by name, and so is an ambiguous match.
* `arms_differ` - if the optimisation arm's model-visible output is identical to native's, the set stops at that run.
  Byte-identical arms are the signature of an inert arm, and nineteen more runs of it are nineteen more runs of nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence

#: Markers that a HookBrake hook actually ran. Any one of them is evidence; none of them is a promise.
HOOK_MARKERS = ("hookbrake", "hbdiag", "[hookbrake:", "hookbrake.cli")


@dataclass
class Guard:
    ok: bool
    reason: str = ""


def hook_loaded(events: Sequence[dict]) -> Guard:
    """Did the hook execute in this run?

    Checked against the command text of every executed command plus any hook-run record the host emits. A hook that
    cannot be seen is not assumed to have run.
    """
    commands: List[str] = []
    for event in events:
        item = event.get("item") or {}
        if item.get("type") == "command_execution":
            commands.append(item.get("command") or "")
        if event.get("type") in ("hook.started", "hook.completed"):
            return Guard(True, f"host reported {event['type']}")
    for command in commands:
        if any(marker in command for marker in HOOK_MARKERS):
            return Guard(True, "hook invocation visible in the command stream")
    return Guard(False, "no hook invocation in the event stream: the arm is native, not optimised")


def task_output(events: Sequence[dict], task_command: str) -> tuple:
    """The output of the task's own command, and nothing else.

    Returns (output, Guard). A hook invocation that happens to be a `command_execution` item is refused explicitly,
    because counting it was exactly the stage 2 error: the arm looked like it had changed the output when all it had
    changed was which command the harness was reading.
    """
    wanted = " ".join(task_command.split())
    matches: List[str] = []
    hook_only: List[str] = []
    for event in events:
        item = event.get("item") or {}
        if item.get("type") != "command_execution":
            continue
        command = " ".join((item.get("command") or "").split())
        output = item.get("aggregated_output") or ""
        if any(marker in command for marker in HOOK_MARKERS):
            hook_only.append(command)
            continue
        if wanted and wanted in command:
            matches.append(output)
    if not matches:
        return "", Guard(False, f"no execution of the task command; saw {len(hook_only)} hook invocation(s) only")
    if len(matches) > 1:
        return matches[-1], Guard(False, f"{len(matches)} executions of the task command: ambiguous, not comparable")
    return matches[0], Guard(True, "task output selected by its own command")


def wrapper_ran(events: Sequence[dict], task_command: str) -> Guard:
    """Did the task's command actually run through `hookbrake wrap`, and did the model receive a smaller output?

    The wrapper route's equivalent of `hook_loaded`. Without it, "the model received compacted output" is an assumption:
    a command can be rewritten and still fail to wrap, and a wrapper can run and still return the original bytes.
    """
    wanted = " ".join(task_command.split())
    wrapped: List[str] = []
    raw_sizes: List[int] = []
    for event in events:
        item = event.get("item") or {}
        if item.get("type") != "command_execution":
            continue
        command = " ".join((item.get("command") or "").split())
        output = item.get("aggregated_output") or ""
        if wanted and wanted not in command:
            continue
        if "hookbrake" not in command or "wrap" not in command:
            continue
        wrapped.append(command)
        raw_sizes.append(len(output))
    if not wrapped:
        return Guard(False, "the task command ran without hookbrake wrap: this is the native path")
    return Guard(True, f"wrapped execution visible, model-visible output {raw_sizes[-1]} chars")


def output_shrank(native_output: str, wrapped_output: str) -> Guard:
    """The wrapper's own claim, checked: the model-visible bytes must be smaller, or there is nothing to measure."""
    if len(wrapped_output) >= len(native_output):
        return Guard(False, f"wrapped output {len(wrapped_output)} is not smaller than native {len(native_output)}")
    return Guard(True, f"{len(native_output)} -> {len(wrapped_output)} chars")


def arms_differ(native_output: str, optimised_output: str) -> Guard:
    """The stop rule: an optimisation arm that produces identical model-visible output is not an arm."""
    if native_output == optimised_output:
        return Guard(False, "the optimisation arm's output is byte-identical to native: stop the set at this run")
    return Guard(True, "the arm changed the output it was asked to change")


def preflight(events: Sequence[dict], task_command: str, *, arm: str) -> Dict[str, object]:
    """Everything a run must pass before its tokens are allowed to count."""
    loaded = hook_loaded(events) if arm != "native" else Guard(True, "native arm needs no hook")
    output, selection = task_output(events, task_command)
    return {"arm": arm, "hook_loaded": loaded.ok, "hook_reason": loaded.reason,
            "task_output_ok": selection.ok, "task_output_reason": selection.reason,
            "task_output_chars": len(output), "valid": loaded.ok and selection.ok}
