"""Cross-harness stdin/stdout JSON hook protocol normalization."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional, Tuple


class HarnessType(str, Enum):
    CLAUDE = "claude"
    GEMINI = "gemini"
    CURSOR = "cursor"
    ANTIGRAVITY = "antigravity"
    CODEX = "codex"
    GENERIC = "generic"


@dataclass
class HookEvent:
    """Normalized representation of a coding-agent PreToolUse / PostToolUse hook event."""

    harness: HarnessType
    phase: str  # "pre_tool" or "post_tool"
    session_id: str
    tool_name: str
    tool_input: Dict[str, Any] = field(default_factory=dict)
    tool_output: str = ""
    is_error: bool = False
    cwd: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)


def _extract_output_text(response: Any) -> Tuple[str, bool]:
    """Extract normalized stdout/text output and error flag from heterogeneous tool responses."""
    if response is None:
        return "", False
    if isinstance(response, str):
        return response, False
    if isinstance(response, dict):
        is_err = bool(response.get("isError") or response.get("is_error") or response.get("success") is False)
        exit_code = response.get("exitCode", response.get("exit_code"))
        if isinstance(exit_code, int) and exit_code != 0:
            is_err = True
        parts = []
        for key in ("stdout", "output", "text", "result"):
            val = response.get(key)
            if isinstance(val, str) and val:
                parts.append(val)
        for err_key in ("stderr", "error"):
            err_val = response.get(err_key)
            if isinstance(err_val, str) and err_val:
                parts.append(err_val)
                is_err = True
        if not parts and isinstance(response.get("content"), list):
            for block in response["content"]:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    parts.append(block["text"])
        if parts:
            return "\n".join(parts), is_err
        return json.dumps(response), is_err
    return str(response), False


def _detect_harness(data: Dict[str, Any], hint: str = "auto") -> HarnessType:
    if hint and hint != "auto":
        return HarnessType(hint.lower())
    if isinstance(data.get("toolCall"), dict):
        return HarnessType.ANTIGRAVITY
    ev = str(data.get("hook_event_name") or data.get("event") or "")
    if ev in ("PreToolUse", "PostToolUse"):
        return HarnessType.CLAUDE
    if ev in ("BeforeTool", "AfterTool"):
        return HarnessType.GEMINI
    if "cursor_version" in data or ev in (
        "beforeShellExecution",
        "afterShellExecution",
        "beforeMCPExecution",
        "afterMCPExecution",
    ):
        return HarnessType.CURSOR
    if "tool_name" in data and "session_id" in data:
        return HarnessType.CLAUDE
    return HarnessType.GENERIC


def parse_hook_event(raw_json: str, harness_hint: str = "auto") -> HookEvent:
    """Parse raw JSON hook input from Claude Code, Gemini CLI, Cursor, or generic runners."""
    data = json.loads(raw_json) if raw_json.strip() else {}
    harness = _detect_harness(data, hint=harness_hint)
    ev_name = str(data.get("hook_event_name") or data.get("hookEventName") or data.get("event") or data.get("phase") or "")

    # Determine phase
    ev_lower = ev_name.lower()
    if any(k in ev_lower for k in ("post", "after")):
        phase = "post_tool"
    elif any(k in ev_lower for k in ("pre", "before")):
        phase = "pre_tool"
    elif "tool_response" in data or "output" in data or "result" in data:
        phase = "post_tool"
    else:
        phase = "pre_tool"

    # Extract tool name and input
    tool_name = str(data.get("tool_name") or data.get("tool") or "")
    tool_input = data.get("tool_input") or data.get("input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {"raw": tool_input}

    if harness == HarnessType.ANTIGRAVITY:
        call = data.get("toolCall") if isinstance(data.get("toolCall"), dict) else {}
        tool_name = str(call.get("name") or tool_name)
        args = call.get("args")
        tool_input = dict(args) if isinstance(args, dict) else {}

    if harness == HarnessType.CURSOR and not tool_name:
        if "command" in data:
            tool_name = "Bash"
            tool_input = {"command": data["command"], **tool_input}
        elif "mcp_tool_name" in data:
            tool_name = str(data["mcp_tool_name"])

    raw_resp = data.get("tool_response")
    if raw_resp is None:
        raw_resp = data.get("tool_output")
    if raw_resp is None:
        raw_resp = data.get("output") if "output" in data else data.get("result")
    output_text, is_err = _extract_output_text(raw_resp)

    session_id = str(
        data.get("session_id")
        or data.get("conversation_id")
        or data.get("conversationId")
        or os.environ.get("HOOKBRAKE_SESSION_ID")
        or "default"
    )
    cwd = str(data.get("cwd") or os.getcwd())

    return HookEvent(
        harness=harness,
        phase=phase,
        session_id=session_id,
        tool_name=tool_name or "unknown",
        tool_input=tool_input,
        tool_output=output_text,
        is_error=is_err,
        cwd=cwd,
        raw=data,
    )


def format_hook_decision(
    event: HookEvent,
    decision: str,
    reason: str = "",
    modified_output: Optional[str] = None,
    warning: str = "",
    rewritten_args: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str]:
    """
    Format a normalized decision ('allow', 'deny', 'warn') into the target harness JSON contract.
    Returns (process_exit_code, stdout_payload).
    """
    if event.phase == "pre_tool":
        if event.harness == HarnessType.CODEX:
            # Codex PreToolUse: exit 0 with hookSpecificOutput. A rewrite needs permissionDecision "allow" plus updatedInput.
            out: Dict[str, Any] = {"hookEventName": "PreToolUse"}
            if decision == "deny":
                out["permissionDecision"] = "deny"
                out["permissionDecisionReason"] = reason
            else:
                if rewritten_args:
                    out["permissionDecision"] = "allow"
                    out["updatedInput"] = rewritten_args
                if warning:
                    out["additionalContext"] = warning
                if len(out) == 1:
                    return 0, ""
            return 0, json.dumps({"hookSpecificOutput": out})
        if event.harness == HarnessType.ANTIGRAVITY:
            # Antigravity reads a JSON decision from stdout; a deny is a hard block, an allow defers to the user's own rules.
            if decision == "deny":
                return 0, json.dumps({"decision": "deny", "reason": reason})
            payload = {"decision": "allow"}
            if warning:
                payload["reason"] = warning
            if rewritten_args:
                payload["overwrite"] = rewritten_args
            return 0, json.dumps(payload)
        if decision == "deny":
            if event.harness == HarnessType.CLAUDE:
                payload = {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                }
            elif event.harness == HarnessType.GEMINI:
                payload = {"decision": "deny", "reason": reason}
            elif event.harness == HarnessType.CURSOR:
                payload = {"permission": "deny", "user_message": reason, "agent_message": reason}
            else:
                payload = {"decision": "deny", "reason": reason}
            return 2, json.dumps(payload)

        if warning:
            if event.harness == HarnessType.CLAUDE:
                return 0, json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "allow",
                            "additionalContext": warning,
                        }
                    }
                )
            if event.harness == HarnessType.GEMINI:
                return 0, json.dumps({"decision": "allow", "systemMessage": warning})
            return 0, json.dumps({"decision": "allow", "warning": warning})
        return 0, ""

    # post_tool phase
    if event.harness == HarnessType.CODEX:
        return 0, ""  # Codex PostToolUse cannot replace a result; HookBrake installs no PostToolUse hook for it
    if event.harness == HarnessType.ANTIGRAVITY:
        return 0, "{}"  # Antigravity PostToolUse cannot change the tool result; its contract is an empty JSON object
    payload: Dict[str, Any] = {}
    notes = [p for p in (warning, reason) if p]
    if event.harness == HarnessType.CLAUDE:
        hook_out: Dict[str, Any] = {"hookEventName": "PostToolUse"}
        if notes:
            hook_out["additionalContext"] = "\n".join(notes)
        if modified_output is not None:
            hook_out["updatedToolOutput"] = modified_output
            if event.tool_name.lower().startswith("mcp__"):
                payload["updatedMCPToolOutput"] = modified_output
        payload["hookSpecificOutput"] = hook_out
    elif event.harness == HarnessType.GEMINI:
        # Gemini CLI AfterTool has no output-replacement field. The documented way to replace what
        # the model sees is decision "deny" + reason ("This text replaces the tool result").
        # https://geminicli.com/docs/hooks/reference/
        if modified_output is not None:
            payload["decision"] = "deny"
            payload["reason"] = modified_output
        if notes:
            payload["systemMessage"] = "\n".join(notes)
    else:
        if modified_output is not None:
            payload["modified_output"] = modified_output
        if notes:
            payload["warning"] = "\n".join(notes)

    if not payload:
        return 0, ""
    return 0, json.dumps(payload)
