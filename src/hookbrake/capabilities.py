"""Host capability matrix: what each host can do, how that was checked, and against which version.

The distinction this module exists to keep is the one the review insisted on: a capability that is missing from the
hook envelope is not necessarily missing from the host. Codex cannot replace a tool result through its hook, but it
can through `hookbrake wrap`; Claude can through `modified_output`. Recording both as "absent" would re-litigate the
same question every phase, so every capability carries its own status and its own surface:

* ``supported``: documented and exercised here, or documented on a named surface with the version recorded.
* ``absent``: the host genuinely cannot do it on any surface found so far.
* ``not-yet-investigated``: nobody has looked. This is not a synonym for absent, and code must treat it as unknown.

`host_capability_term` turns this into the value the net-benefit controller takes for its `host_capability` term: a
host that can replace tool output in place needs no extra model call, so the term is 0; a host that cannot, or one
nobody has investigated, yields ``UNKNOWN`` so the controller rejects instead of assuming.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .netbenefit import UNKNOWN

SUPPORTED = "supported"
ABSENT = "absent"
NOT_YET_INVESTIGATED = "not-yet-investigated"
STATUSES = (SUPPORTED, ABSENT, NOT_YET_INVESTIGATED)


@dataclass(frozen=True)
class Capability:
    name: str
    status: str
    surface: str
    checked_against: str
    how_checked: str
    note: str = ""

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, got {self.status!r}")


# Checked 13 Dec 2026. Nothing here was exercised against a live host binary in this environment; where a status is
# `supported` it is supported by a named documented surface, and `checked_against` says what that surface was.
MATRIX: Dict[str, Tuple[Capability, ...]] = {
    "claude": (
        Capability("replace_tool_output", SUPPORTED, "PostToolUse hook `modified_output`",
                   "Claude Code hooks documentation, 13 Dec 2026",
                   "documented field; not exercised live here"),
        Capability("session_identity", SUPPORTED, "hook envelope `session_id`",
                   "hook envelope documentation, 13 Dec 2026", "read from the envelope"),
        Capability("usage_split", SUPPORTED, "session transcript `message.usage`",
                   "measured third-party corpus, Claude Code 2.1.238",
                   "documented from a measured corpus, not vendor docs; not verified here",
                   "the status line reports the context window only, so it is the wrong surface for the split"),
        Capability("pre_tool_block", SUPPORTED, "PreToolUse hook exit status",
                   "Claude Code hooks documentation, 13 Dec 2026", "documented"),
    ),
    "codex": (
        Capability("replace_tool_output", ABSENT, "PostToolUse hook",
                   "Codex hook documentation, 13 Dec 2026",
                   "the hook returns no replacement field",
                   "replacement exists only inside `hookbrake wrap`; the hook itself cannot do it"),
        Capability("session_identity", SUPPORTED, "hook stdin JSON `session_id` (shared by every command hook)",
                   "Codex hooks documentation, 13 Dec 2026", "documented field, alongside transcript_path"),
        Capability("usage_split", SUPPORTED, "`codex exec --json` per-turn Usage; rollout total_token_usage",
                   "published exec_events.rs, 13 Dec 2026",
                   "documented from the published source; not run against a live binary"),
        Capability("pre_tool_block", SUPPORTED, "`PreToolUse` explicit denial",
                   "Codex hooks documentation, 13 Dec 2026",
                   "documented: a supported hook blocks by returning an explicit denial; a PreToolUse error or "
                   "malformed response lets the tool run"),
    ),
    "gemini": (
        Capability("replace_tool_output", NOT_YET_INVESTIGATED, "unknown",
                   "packages/core/src/hooks/types.ts read 13 Dec 2026",
                   "hook output types carry a decision, not a replacement payload; no other surface checked",
                   "decision-only hook output is not the same as the host never being able to"),
        Capability("session_identity", SUPPORTED, "hook input `session_id` (HookInput interface)",
                   "packages/core/src/hooks/types.ts, 13 Dec 2026", "documented field in the base hook input"),
        Capability("usage_split", SUPPORTED, "headless `--output-format json` stats block",
                   "gemini-cli headless documentation, 13 Dec 2026", "documented; not run against a live binary"),
        Capability("pre_tool_block", SUPPORTED, "hook output `decision: 'block' | 'deny'`",
                   "packages/core/src/hooks/types.ts, 13 Dec 2026",
                   "documented: isBlockingDecision() is true for block or deny"),
    ),
    "cursor": (
        Capability("replace_tool_output", NOT_YET_INVESTIGATED, "unknown",
                   "cursor hooks documentation names permission/user_message/agent_message/continue/failClosed",
                   "documented surface has no replacement field; no other surface checked yet",
                   "the documented hook envelope cannot replace output, which is not the same as the host never being "
                   "able to"),
        Capability("session_identity", NOT_YET_INVESTIGATED, "unknown", "no source checked yet", "not investigated"),
        Capability("usage_split", NOT_YET_INVESTIGATED, "unknown", "no source checked yet", "not investigated"),
        Capability("pre_tool_block", NOT_YET_INVESTIGATED, "unknown", "no source checked yet", "not investigated"),
    ),
    "antigravity": (
        Capability("replace_tool_output", NOT_YET_INVESTIGATED, "unknown", "no source checked yet", "not investigated"),
        Capability("session_identity", NOT_YET_INVESTIGATED, "unknown", "no source checked yet", "not investigated"),
        Capability("usage_split", NOT_YET_INVESTIGATED, "unknown", "no source checked yet", "not investigated"),
        Capability("pre_tool_block", NOT_YET_INVESTIGATED, "unknown", "no source checked yet", "not investigated"),
    ),
}


def capability(host: str, name: str) -> Optional[Capability]:
    for entry in MATRIX.get(host, ()):
        if entry.name == name:
            return entry
    return None


def status(host: str, name: str) -> str:
    entry = capability(host, name)
    return entry.status if entry is not None else NOT_YET_INVESTIGATED


def host_capability_term(host: str) -> object:
    """The controller's `host_capability` term: 0 when no extra model call is needed, else UNKNOWN.

    A host that can replace the tool output in place needs no retrieval turn, so the term is a known zero. A host
    that cannot, and a host nobody has investigated, both yield UNKNOWN, which the controller turns into a rejection
    with the term named rather than a silent assumption of zero cost.
    """
    entry = capability(host, "replace_tool_output")
    if entry is not None and entry.status == SUPPORTED:
        return 0
    return UNKNOWN
