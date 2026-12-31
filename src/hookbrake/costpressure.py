"""Optional cost-pressure instruction: one sentence, once per session, aimed at the number of tool calls.

HookBrake's other levers change what the model reads. This one changes how much it decides to go and look at. It was
measured before it was built: 40 paired runs across five task families on Codex 0.180.0, all correctness-equal, gave a
median of 0.906 across families, with two wins (0.768 on a long build failure, 0.838 on a small output), three washes
(0.906, 0.954, 0.976) and no correctness loss. The mechanism is the call count: it helps where the plain agent spends a
call looking around, and does nothing where the task already fixes how many calls are needed.

The text is exactly the text that was measured. Do not paraphrase it: a different sentence is a different experiment.
Off by default, switched on with `hookbrake features enable cost_pressure`, and it never changes a decision.
"""

from __future__ import annotations

from typing import Optional

from .adapters import HarnessType, HookEvent
from .config import HookBrakeConfig
from .state import StateStore

EVENT = "cost_pressure_note_sent"

# Measured, not written for the page: this is the sentence the 40 paired runs used, word for word.
NOTE = (
    "Token efficiency is part of how this task is scored. Unnecessary tool calls, repeated reads of files or command "
    "output you have already seen, and re-running a command whose result you already have all count against the score. "
    "Be efficient."
)

# The hosts whose pre-tool contract can carry text to the model without changing the decision. Codex is where it was
# measured; Claude Code uses the same additionalContext field, and the others have no channel that reaches the model
# on an allow.
HOSTS = (HarnessType.CODEX, HarnessType.CLAUDE)


def note_once(store: Optional[StateStore], session_id: str) -> str:
    """The note, if this session has not already had it. Marks it as sent."""
    if store is None or not session_id:
        return ""
    try:
        if store.has_metric(session_id, EVENT):
            return ""
        store.record_metric(session_id, EVENT, reason="sent")
    except Exception:  # noqa: BLE001 - a state failure must not cost the note or the session
        return NOTE
    return NOTE


def note_for(event: HookEvent, store: Optional[StateStore], config: HookBrakeConfig) -> str:
    """Return the instruction when it is due for this event, else an empty string. Marks it as sent."""
    if not getattr(config, "cost_pressure_note", False) or store is None:
        return ""
    if event.phase != "pre_tool" or event.harness not in HOSTS:
        return ""
    return note_once(store, event.session_id)
