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

import re
import shlex
from dataclasses import dataclass
from pathlib import Path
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


def _wrapped_task_command(command: str, task_command: str) -> bool:
    """Does this command line run the task through `hookbrake wrap`, with the original text in its --cmd-file?

    A wrapped run hides the original command inside the file the wrapper reads, so matching the command text directly
    would call every wrapped run "not the task". The file is the evidence: if it holds the task command, the task is
    what ran.
    """
    if "hookbrake" not in command or " wrap" not in command:
        return False
    # Path B: the command is `hookbrake wrap -- <task command>` typed by the agent, with the text visible.
    if " wrap -- " in command or " wrap --" in command:
        tail = command.split(" wrap --", 1)[1].strip()
        if " ".join(tail.split()) == " ".join(task_command.split()):
            return True
    match = re.search(r"--cmd-file\s+(\S+)", command)
    if not match:
        return False
    raw = match.group(1).strip("'\"")
    try:
        content = Path(raw).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return False
    return " ".join(content.split()) == " ".join(task_command.split())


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
        wrapped = _wrapped_task_command(command, task_command)
        if not wrapped and any(marker in command for marker in HOOK_MARKERS):
            hook_only.append(command)
            continue
        if wrapped or (wanted and wanted in command):
            matches.append(output)
    if not matches:
        return "", Guard(False, f"no execution of the task command; saw {len(hook_only)} hook invocation(s) only")
    non_empty = [m for m in matches if m]
    if len({m for m in non_empty}) > 1:
        return non_empty[-1], Guard(False, f"{len(non_empty)} different outputs for the task command: ambiguous")
    if not non_empty:
        return "", Guard(False, "the task command ran and produced no output")
    return non_empty[-1], Guard(True, "task output selected by its own command, wrapped or not")


def wrapper_ran(events: Sequence[dict], task_command: str) -> Guard:
    """Did the task's command actually run through `hookbrake wrap`, and did the model receive a smaller output?

    The wrapper route's equivalent of `hook_loaded`. Without it, "the model received compacted output" is an assumption:
    a command can be rewritten and still fail to wrap, and a wrapper can run and still return the original bytes.
    """
    wrapped: List[str] = []
    raw_sizes: List[int] = []
    for event in events:
        item = event.get("item") or {}
        if item.get("type") != "command_execution":
            continue
        command = " ".join((item.get("command") or "").split())
        output = item.get("aggregated_output") or ""
        if not _wrapped_task_command(command, task_command):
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

#: Tool-call item types across the hosts this programme drives.
_TOOL_ITEM_TYPES = ("command_execution", "mcp_tool_call", "file_change", "web_search", "patch_apply")
#: Commands that wait on something rather than do work: a poll, not a solve step.
_POLL_RX = re.compile(r"\b(sleep|wait|watch|tail\s+-f|ps\b|pgrep|until|timeout\s+\d+|curl\s+-s.*health)")


def call_accounting(events: Sequence[dict]) -> Dict[str, object]:
    """The call accounting, with each quantity counted separately and unknowns left unknown.

    The supervisor's correction, and it is right: "one initial request plus one per completed tool call" is a
    serial-loop derivation. Once a host returns several tool calls from one turn, or runs them in parallel, the loop
    collapses and that formula overstates. The fields below are counted from what the stream actually shows, and a
    quantity the stream does not carry is reported as ``None`` - unknown - rather than derived to fill the gap.

    * ``provider_requests`` - requests actually sent to the provider. **Unknown** from a host event stream: the host
      reports tokens and items, never a request count. Left ``None``.
    * ``model_turns`` - assistant outputs observed (``agent_message`` items). A turn is what the model returned.
    * ``tool_calls`` - tool-call items, counted once each even when the host emits both ``item.started`` and
      ``item.completed`` for the same call.
    * ``tool_batches`` - maximal runs of tool calls with no assistant message between them. This is the count that
      matters for round trips: a batch of five calls returned together costs one result-carrying request, not five.
    * ``polling_operations`` - tool calls whose command waits on something rather than doing work.
    * ``inferred_round_trips_lower_bound`` - model turns plus tool batches: every assistant turn was at least one
      request, and every batch needs at least one request to carry its results back. A **lower bound**, and it is
      labelled as one; the true count is unknown because a request that produced nothing visible leaves no trace.
    * ``inferred_round_trips_upper_bound`` - model turns plus tool calls, which is the serial-loop figure the earlier
      instrument reported. It is an upper bound, not a count, and reporting it alone was the defect being corrected.
    """
    turns = 0
    tool_calls = 0
    batches = 0
    polls = 0
    seen: set = set()
    in_batch = False
    for event in events:
        etype = event.get("type") or ""
        item = event.get("item") or {}
        itype = item.get("type") or ""
        if itype == "agent_message":
            if etype == "item.completed":
                turns += 1
                in_batch = False
            continue
        if itype in _TOOL_ITEM_TYPES:
            key = item.get("id") or (itype, item.get("command"), id(item))
            if etype == "item.started":
                if not in_batch:
                    batches += 1
                    in_batch = True
                if key in seen:
                    continue
                seen.add(key)
                tool_calls += 1
                command = item.get("command") or ""
                if command and _POLL_RX.search(str(command)):
                    polls += 1
            elif etype == "item.completed":
                if key not in seen:
                    seen.add(key)
                    tool_calls += 1
                    if not in_batch:
                        batches += 1
                        in_batch = True
                    command = item.get("command") or ""
                    if command and _POLL_RX.search(str(command)):
                        polls += 1
    if batches == 0 and tool_calls:
        batches = 1
    return {
        "provider_requests": None,
        "model_turns": turns,
        "tool_calls": tool_calls,
        "tool_batches": batches,
        "polling_operations": polls,
        "inferred_round_trips_lower_bound": turns + batches if (turns or tool_calls) else None,
        "inferred_round_trips_upper_bound": turns + tool_calls if (turns or tool_calls) else None,
        "basis": "counted from host event items; provider request count is not reported by the host and is left unknown",
    }


def canary_gate(positive: Guard, negative: Guard, *, arm: str) -> Guard:
    """The gate every benchmark arm must pass before any allowance is spent on it.

    A positive canary proves the intended mechanism reached the model: the wrapped arm's model-visible output carries
    the wrapper's own marker and differs from the native output. A negative canary proves the arm does not fire when it
    should not: a command the product must leave alone comes back byte-identical.

    Both are required. An arm that fails either is BLOCKED, not "a null result", and no further run in that arm is
    authorised until it passes.
    """
    if not positive.ok:
        return Guard(False, f"BLOCKED: {arm} positive canary failed - {positive.reason}")
    if not negative.ok:
        return Guard(False, f"BLOCKED: {arm} negative canary failed - {negative.reason}")
    return Guard(True, f"{arm} canaries passed: mechanism reached the model, and the control stayed inert")
