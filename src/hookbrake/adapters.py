"""Cross-harness stdin/stdout JSON hook protocol normalization."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional, Tuple

from . import hostcheck as _hostcheck
from . import session_identity as _session_identity

# The names that mean "this call runs a shell command". One list, here, because it was copied into three other
# modules and a host name added where the firewall looks is not added where the loop breaker and the CLI look. Grok
# Build names its shell tool `run_terminal_command` (xai-org/grok-build, crates/codegen/xai-grok-pager/docs/user-guide/
# 10-hooks.md): without it, a real Grok PreToolUse call parsed cleanly, carried its command, and was never judged - a
# guard that silently did not run, which looks exactly like a guard that passed.
SHELL_TOOLS = frozenset({"bash", "bash_command", "run_command", "run_shell_command", "run_terminal_command", "shell",
                         "execute_command", "terminal"})


class HarnessType(str, Enum):
    CLAUDE = "claude"
    # Grok Build is the engine behind Cursor's CLI. It has its own project hook file (`.grok/hooks`) and its own
    # post-tool replacement contract (`hookSpecificOutput.updatedToolOutput`), which is the one channel in this
    # project with a live observation behind it (14 Dec 2026). The adapter is PREPARED, not verified: that
    # observation cannot be repeated until the Cursor pool resets, so it ships disabled by default.
    GROK = "grok"
    GEMINI = "gemini"
    CURSOR = "cursor"
    ANTIGRAVITY = "antigravity"
    CODEX = "codex"
    GENERIC = "generic"


# Hosts whose shell calls arrive with the command at the top level and no tool_name. Cursor's shape was the only one
# mapped for a while, which is why grok and generic denied every call once an unjudgeable payload started denying.
_TOP_LEVEL_COMMAND_HOSTS = (HarnessType.CURSOR, HarnessType.GROK, HarnessType.GENERIC)

# The host list, in one place. The installer, the CLI, the README table and docs/support-matrix.md are all checked
# against this by tests/test_host_support_docs.py, because a host list that disagrees with itself is how a supported
# host ended up denying every call: the adapter knew grok, the installer wired grok, and `hookbrake disable --host
# grok` was rejected by the argument parser.
# status:
#   supported      - the installer wires it and its payload shape is mapped and tested.
#   prepared       - the installer can wire it, but its payload shape is unverified, so it is off by default.
#   warn-and-allow - not a host. A bucket for third-party runners: no installer flag, and a payload it cannot map
#                    warns once per session and runs unguarded rather than pretending to guard.
HOST_SUPPORT = {
    "claude": {"label": "Claude Code", "status": "supported"},
    "gemini": {"label": "Gemini CLI", "status": "supported"},
    "cursor": {"label": "Cursor", "status": "supported"},
    "codex": {"label": "Codex CLI", "status": "supported"},
    "antigravity": {"label": "Antigravity CLI", "status": "supported"},
    "grok": {"label": "Grok Build", "status": "prepared"},
    "generic": {"label": "Generic / other hosts", "status": "warn-and-allow"},
}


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
    # B4: the two streams are kept apart instead of being joined and having stderr imply failure. `tool_output`
    # above stays the joined form so existing callers keep working; these are additive.
    stdout: str = ""
    stderr: str = ""
    exit_code: Optional[int] = None
    # Tri-state, never defaulted: "success" or "failure" only when the host said so (an explicit error flag, an
    # exit status, or a host outcome), otherwise "unknown". A caller that needs an answer must handle "unknown"
    # rather than read a missing error field as success (audit finding B4).
    outcome: str = "unknown"
    # B5: where the session identity came from, and whether stateful checks are safe to run for this event.
    session_identity: str = "host"          # "host" | "none"
    stateful_allowed: bool = True           # False when the host gave no session identity
    stateful_reason: str = ""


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


def _extract_streams(response: Any) -> Tuple[str, str, Optional[int], str]:
    """(stdout, stderr, exit_code, outcome) with the streams kept apart and the outcome never guessed.

    Only evidence from the host sets an outcome: an explicit error flag, a non-zero exit status, a host success
    flag, or a string `status`. Everything else is "unknown", which is a real answer and not a synonym for
    success. A command that writes a warning to stderr and exits 0 is a success (finding B4).
    """
    if response is None:
        return "", "", None, "unknown"
    if isinstance(response, str):
        return response, "", None, "unknown"
    if not isinstance(response, dict):
        return str(response), "", None, "unknown"

    exit_code = response.get("exitCode", response.get("exit_code"))
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        exit_code = None
    stdout_parts = []
    for key in ("stdout", "output", "text", "result"):
        val = response.get(key)
        if isinstance(val, str) and val:
            stdout_parts.append(val)
    stderr = response.get("stderr")
    if not isinstance(stderr, str):
        stderr = ""
    if not stdout_parts and isinstance(response.get("content"), list):
        for block in response["content"]:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                stdout_parts.append(block["text"])
    if not stderr:
        err_val = response.get("error")
        if isinstance(err_val, str) and err_val:
            stderr = err_val
    stdout = "\n".join(stdout_parts) if stdout_parts else ("" if (stderr or exit_code is not None) else json.dumps(response))

    outcome = "unknown"
    explicit_err = response.get("isError", response.get("is_error"))
    if explicit_err is True:
        outcome = "failure"
    elif explicit_err is False:
        # The host said the tool did not error. That is evidence of success even with no exit status: the hook
        # envelope carries this flag instead of an exit code.
        outcome = "success"
    if response.get("success") is False:
        outcome = "failure"
    elif response.get("success") is True and outcome == "unknown":
        outcome = "success"
    status = response.get("status")
    if isinstance(status, str) and status.lower() in ("success", "succeeded", "ok"):
        outcome = "success"
    elif isinstance(status, str) and status.lower() in ("failure", "failed", "error"):
        outcome = "failure"
    if exit_code is not None:
        outcome = "success" if exit_code == 0 else "failure"
    return stdout, stderr, exit_code, outcome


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

    # Extract tool name and input. Grok Build sends camelCase (`toolName`, `toolInput`, `sessionId`) alongside the
    # snake_case event names; Cursor's compatibility files send neither. Before this, a real Grok PreToolUse payload
    # parsed to an event with no command, which is unjudgeable, which warn-and-allows: an opted-in Grok install was
    # told it was guarded and was not. The camelCase keys are read for every host because reading them costs nothing
    # and a host that sends them is a host that would otherwise be silently unguarded.
    tool_name = str(data.get("tool_name") or data.get("toolName") or data.get("tool") or "")
    tool_input = data.get("tool_input") or data.get("toolInput") or data.get("input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {"raw": tool_input}

    # Antigravity has two payload shapes in the wild: the legacy toolCall envelope and the Agent Plugins 1.1.0
    # envelope (hook_event_name / tool_name / tool_input). Only the legacy shape carries a toolCall, so this branch
    # may override only when one is actually there. It used to replace tool_input with {} unconditionally, which
    # blanked a good command on the Agent Plugins path; an event with no command is unjudgeable, and unjudgeable
    # denies, so every Antigravity tool call was blocked. See tests/host_shapes.json for the shapes that must parse.
    if harness == HarnessType.ANTIGRAVITY:
        call = data.get("toolCall")
        if isinstance(call, dict):
            tool_name = str(call.get("name") or tool_name)
            args = call.get("args")
            if isinstance(args, dict):
                tool_input = dict(args)

    # Cursor, Grok Build and generic runners put the command at the top level and send no tool_name for a shell
    # call. Without this lift the event carries neither a tool name nor a command, so it is unjudgeable and the
    # hook denies every call from that host - the same outage as the Antigravity blank, one host at a time. One
    # lift, every host that needs it: a host whose shape is not mapped here must not be offered by the installer.
    if harness in _TOP_LEVEL_COMMAND_HOSTS:
        top_command = data.get("command")
        if isinstance(top_command, str) and top_command.strip() and not tool_input.get("command"):
            tool_input = {"command": top_command, **tool_input}
            tool_name = tool_name or "Bash"
        if not tool_name and "mcp_tool_name" in data:
            tool_name = str(data["mcp_tool_name"])

    raw_resp = data.get("tool_response")
    if raw_resp is None:
        raw_resp = data.get("tool_output")
    if raw_resp is None:
        raw_resp = data.get("output") if "output" in data else data.get("result")
    output_text, _legacy_err = _extract_output_text(raw_resp)
    stdout_text, stderr_text, exit_code, outcome = _extract_streams(raw_resp)
    # The old inference (any stderr means error) is what recorded a successful command that logged a warning as a
    # failure, which then fed the loop breaker and the rerun delta the wrong baseline (finding B4). The flag now
    # follows the host's own evidence only; when there is none, `outcome` says "unknown" and this stays False.
    is_err = outcome == "failure"

    # B5: the literal "default" made every session without a host identity share one bucket, so one workspace's
    # repeats blocked another's legitimate calls. A host identity is used when it exists. When it does not, the
    # stateful checks are declined for this call (each call gets its own scope, so nothing accumulates) and the
    # refusal is recorded rather than silent.
    host_session = (data.get("session_id") or data.get("sessionId") or data.get("conversation_id")
                    or data.get("conversationId") or os.environ.get("HOOKBRAKE_SESSION_ID"))
    cwd = str(data.get("cwd") or os.getcwd())
    # P06.1: the host id alone is not an identity. The scope is the host id namespaced by the exact project identity,
    # the worktree and branch, the integration and the policy generation, and it is an opaque digest - state is keyed
    # on it, and it is safe to put in model-visible text because it spells out neither a path nor an account.
    # The harness's own value, not str(Enum): str(HarnessType.CLAUDE) renders as "HarnessType.CLAUDE", which
    # produced a different scope id from the one every other caller derives for the same session.
    _harness_name = getattr(harness, "value", None) or str(harness or "")
    scope = _session_identity.derive(host_session, cwd, integration=_harness_name,
                                     policy_generation=str(data.get("policy_generation") or ""))
    session_id = scope.scope_id
    session_identity = scope.source
    stateful_allowed = scope.stateful
    stateful_reason = "" if scope.stateful else scope.reason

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
        stdout=stdout_text,
        stderr=stderr_text,
        exit_code=exit_code,
        outcome=outcome,
        session_identity=session_identity,
        stateful_allowed=stateful_allowed,
        stateful_reason=stateful_reason,
    )


_ALLOW_HINT_BOOL = (
    ("destructive", "block_destructive_commands"),
    ("fork-bomb", "block_destructive_commands"),
    ("disk-write", "block_destructive_commands"),
    ("sensitive", "block_exfiltration"),
    ("exfil", "block_exfiltration"),
    ("secret-in-commit", "block_exfiltration"),
)
_ALLOW_HINT_LIMIT = (
    ("loop-breaker", "max_identical_retries"),
    ("read-thrash", "max_unchanged_rereads"),
    ("ping-pong", "max_ping_pong_cycles"),
)
_ALLOW_HINT_OTHER = (
    ("force-push-primary", "To allow it, push from your own terminal; HookBrake only blocks a force-push to the primary branch."),
    ("protected-path", "If this path is a false alarm, take it out of protected_paths (`hookbrake config set protected_paths ...`)."),
    ("self-protect", "HookBrake will not edit its own hook configuration; edit that file yourself if that is what you want."),
    ("config-error", "Fix the file named in the message, then run `hookbrake doctor`."),
)


def deny_reason_with_allow_hint(reason: str) -> str:
    """Add one plain-English line saying how to allow a command that a rule blocked.

    Only reasons that carry a HookBrake rule tag are touched, and a reason that already explains its own way
    out is left alone, so the model (and the user reading the transcript) sees what was blocked, why, and the
    shortest legitimate way to do it anyway.
    """
    if not isinstance(reason, str) or not reason.startswith("[hookbrake:"):
        return reason
    if "To allow" in reason or "false alarm" in reason or "Fix the file named" in reason or "edit that file yourself" in reason:
        return reason
    end = reason.find("]")
    rule = reason[len("[hookbrake:"):end] if end > 0 else ""
    for prefix, switch in _ALLOW_HINT_BOOL:
        if rule.startswith(prefix):
            return reason + (f" To allow this command, run it yourself in a terminal, or set {switch} = false "
                             f"(`hookbrake config set {switch} false`).")
    for prefix, switch in _ALLOW_HINT_LIMIT:
        if rule.startswith(prefix):
            return reason + (f" To allow it, raise the limit (`hookbrake config set {switch} 10`) or run the "
                             "command yourself.")
    for prefix, text in _ALLOW_HINT_OTHER:
        if rule.startswith(prefix):
            return reason + " " + text
    return reason + " To allow it, run the command yourself, or review the rules with `hookbrake config list`."


# Which post-tool replacement channel a host actually has, and for what purpose. The distinction is not cosmetic:
# on a host with no channel the model keeps the original output, so nothing may be recorded as saved (directive
# 5.1.3), and on Gemini the only way to change the result is a `decision: deny` that reports the tool as failed,
# which the directive forbids for compression and permits only as a mandatory security action (03.8, 5.1).
REPLACEMENT_EVIDENCE = {
    HarnessType.GROK: "observed-live-once",
    HarnessType.CLAUDE: "documented",
    HarnessType.CURSOR: "unverified",
    HarnessType.GENERIC: "unverified",
    HarnessType.GEMINI: "documented-deny",
    HarnessType.CODEX: "none",
    HarnessType.ANTIGRAVITY: "none",
}

# A live observation belongs to a channel, not to a host family. The one observation that exists was made on Grok
# Build's own contract (`hookSpecificOutput.updatedToolOutput` written to `.grok/hooks`, with `updatedMCPToolOutput`
# as the MCP alias): a 15,982-character MCP result came back as 5,372 and the model then globbed an artifact path
# that appears only in the replacement's footer, so it can only have read the replacement. The field this adapter
# emits for Cursor (`modified_output`) is not that channel, and the Cursor-branded `updated_mcp_tool_output` in
# `.cursor/hooks.json` was never observed either: on that build the engine refused `.cursor/hooks.json` outright
# because `cursor_hook_entries` was off. So a host may have an observed channel and an unverified one at once, and
# the record says which is which rather than lending one channel's evidence to the other.
OBSERVED_DELIVERY = {
    "grok-build": {
        "channel": "hookSpecificOutput.updatedToolOutput (+ updatedMCPToolOutput) via .grok/hooks",
        "observation": "observed live once, 14 Dec 2026: 15,982 -> 5,372 characters, and the model read a path "
                       "that exists only in the replacement's footer",
        "host_family": HarnessType.GROK,
    },
}


def replacement_channel(event: HookEvent, purpose: str = "optimization") -> str:
    """The post-tool replacement channel this host has for that purpose, or "" when it has none."""
    if event.phase != "post_tool":
        return ""
    if event.harness in (HarnessType.CODEX, HarnessType.ANTIGRAVITY):
        return ""
    if event.harness == HarnessType.GEMINI:
        return "deny-security" if purpose == "security" else ""
    if event.harness in (HarnessType.CLAUDE, HarnessType.GROK):
        return "updatedToolOutput"
    return "modified_output"


def replacement_observed(event: HookEvent) -> str:
    """The live observation that covers a channel in this host family, if one exists, named by channel.

    Empty when no observation covers any channel this host uses. It never upgrades the emitted field's own evidence:
    a channel that was seen is a different channel from the one being emitted unless the names match.
    """
    for name, obs in OBSERVED_DELIVERY.items():
        if obs["host_family"] == event.harness:
            return f"{name}:{obs['channel']}"
    return ""


def replacement_evidence(event: HookEvent) -> str:
    """How well delivery of a replacement is established for this host: documented, unverified, or none.

    None of these is `live`: no host has been asked whether the field arrives, so no record may say it did.
    """
    return REPLACEMENT_EVIDENCE.get(event.harness, "unverified")


def format_hook_decision(
    event: HookEvent,
    decision: str,
    reason: str = "",
    modified_output: Optional[str] = None,
    warning: str = "",
    rewritten_args: Optional[Dict[str, Any]] = None,
    replacement_purpose: str = "optimization",
) -> Tuple[int, str]:
    """
    Format a normalized decision ('allow', 'deny', 'warn') into the target harness JSON contract.
    Returns (process_exit_code, stdout_payload).
    """
    if decision == "deny" and reason:
        reason = deny_reason_with_allow_hint(reason)
    if decision == "deny":
        # One funnel for every deny this build emits, so the host self-check can see that the deny path actually fired
        # for its probe. `note_deny` returns before touching the disk unless the command names a probe marker.
        try:
            command = str((event.tool_input or {}).get("command") or "")
            if _hostcheck.PROBE_MARKER in command:
                from .config import _default_home

                _hostcheck.note_deny(event.harness.value, command, _default_home())
        except Exception:  # noqa: BLE001 - recording must never change the decision
            pass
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
        # Agent Plugins 1.1.0 (host 1.6.1): a PostToolUse handler's only output is `additional_context`. The schema
        # requires it and forbids any other property, and the host logs "wrote invalid output and is ignored: neither
        # additional_context nor decision" for the empty object this used to return - so the hook ran and said nothing.
        # There is no field for replacing the tool result: the Antigravity post-tool path cannot compact, it can only
        # add a note. Nothing to say means no output at all, which is valid.
        antigravity_notes = [p for p in (warning, reason) if p]
        if antigravity_notes:
            return 0, json.dumps({"additional_context": "\n".join(antigravity_notes)})
        return 0, ""
    payload: Dict[str, Any] = {}
    notes = [p for p in (warning, reason) if p]
    if event.harness in (HarnessType.CLAUDE, HarnessType.GROK):
        # Grok Build's own contract, the one channel observed live (14 Dec 2026): hookSpecificOutput.updatedToolOutput,
        # with updatedMCPToolOutput as the MCP alias. Prepared from that observation, not re-verified here.
        hook_out: Dict[str, Any] = {"hookEventName": "PostToolUse"}
        if notes:
            hook_out["additionalContext"] = "\n".join(notes)
        if modified_output is not None:
            hook_out["updatedToolOutput"] = modified_output
            if event.tool_name.lower().startswith("mcp__"):
                payload["updatedMCPToolOutput"] = modified_output
        payload["hookSpecificOutput"] = hook_out
    elif event.harness == HarnessType.GEMINI:
        # Gemini CLI AfterTool has no output-replacement field. The documented `decision: deny` + reason route
        # does replace what the model sees, but it reports the tool as failed, so it is used only for a mandatory
        # security action and never to deliver a compressed result (directive 03.8, 5.1). The optimisation route
        # is the tail-call channel (`hookSpecificOutput.tailToolCallRequest`), which is not wired here.
        if modified_output is not None and replacement_purpose == "security":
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
