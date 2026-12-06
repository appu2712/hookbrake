"""Optional output-style note: ask the model, once per session, to keep its replies short.

HookBrake's other levers shrink what the model reads. This one aims at what the model writes
(output tokens cost several times more than input). The note is sent once per session through the
hook's context channel on the first tool call, only for harnesses where that channel reaches the
model (Claude Code format). Off by default. Whether it lowers output tokens without hurting quality
is a hypothesis until a same-task test says so.
"""

from __future__ import annotations

from typing import Optional

from .adapters import HarnessType, HookEvent
from .config import HookBrakeConfig
from .state import StateStore

EVENT = "style_note_sent"

NOTE = (
    "[hookbrake:style] Keep replies short. Report results and decisions, not the steps you took. "
    "Do not restate the task, and do not repeat what a tool output or diff already shows. "
    "Never shorten code, commands, file paths, error messages or warnings, and give full detail when the user asks for it."
)


def style_note_for(event: HookEvent, store: Optional[StateStore], config: HookBrakeConfig) -> str:
    """Return the note when it is due for this event, else an empty string. Marks it as sent."""
    if not config.concise_output_note or store is None:
        return ""
    if event.phase != "pre_tool" or event.harness != HarnessType.CLAUDE:
        return ""
    if store.has_metric(event.session_id, EVENT):
        return ""
    store.record_metric(event.session_id, EVENT, reason="sent")
    return NOTE
