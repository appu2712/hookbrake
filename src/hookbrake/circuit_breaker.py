"""Git-aware stateful circuit-breaker to stop stalled zero-progress agent loops."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from dataclasses import dataclass
from typing import Tuple

from .adapters import HookEvent
from .config import HookBrakeConfig
from .state import StateStore, compute_git_state_hash

_READ_TOOLS = {"read", "read_file", "view_file"}
_WRITE_TOOLS = {"write", "edit", "multiedit", "write_to_file", "replace_file_content", "multi_replace_file_content"}


# Repeating a read-only local git inspection (waiting for CI, a deploy or another process) is legitimate, so it gets a
# higher identical-repeat limit than other commands. Anything with shell operators, redirects or substitution is not
# treated as read-only. Mutating or failing commands keep the normal limit (config.max_identical_retries).
READONLY_POLL_LIMIT = 20
_READONLY_GIT = re.compile(
    r"^git(?:\s+-C\s+(?:\"[^\"]*\"|'[^']*'|[^\s\"']\S*))?\s+(?:"
    r"(?:status|log|diff|show|rev-parse|ls-files|describe)(?:\s+(?:--?[A-Za-z][\w-]*(?:=[\w./:@^~-]+)?|[\w./:@^~-]+))*"
    r"|remote\s+-v"
    r"|branch(?:\s+(?:--list|-a|-r|-v|-vv))*"
    r")\s*$"
)


def _is_readonly_poll(event: HookEvent) -> bool:
    if event.tool_name.strip().lower() not in {"bash", "run_command", "run_shell_command", "shell", "execute_command", "terminal"}:
        return False
    cmd = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "").strip()
    if not cmd or len(cmd) > 300 or re.search(r"[;&|<>`$()\n\\]", cmd):
        return False
    if re.search(r"\s--output(?:=|\s)|\s-o\s|\s--ext-diff|\s--textconv", cmd):
        return False
    return bool(_READONLY_GIT.match(cmd))


@dataclass
class LoopDecision:
    allowed: bool
    reason: str = ""
    loop_type: str = ""
    target_key: str = ""


def _normalize_target_key(event: HookEvent) -> str:
    tool = event.tool_name.strip()
    inp = event.tool_input
    if "command" in inp or "CommandLine" in inp:
        cmd = str(inp.get("command") or inp.get("CommandLine") or "").strip()
        cmd = re.sub(r"\s+", " ", cmd)
        return f"{tool}:{cmd[:80]}"
    for k in ("file_path", "path", "TargetFile", "target_file", "query", "pattern"):
        if k in inp and inp[k]:
            return f"{tool}:{str(inp[k])[:80]}"
    return tool


_SHELL_COMMAND_KEYS = ("command", "CommandLine")


def _canonical_input(tool_name: str, tool_input: dict) -> dict:
    """Fold cosmetic shell differences (extra spaces, quote style) so retries of one command hash alike.

    Only the command string of shell tools changes. Tokens are compared after shell parsing, so `git 'log'` and
    `git log` match, while `echo "a b"` and `echo a b` stay different. Unparseable commands keep their raw text."""
    if tool_name.strip().lower() not in {"bash", "run_command", "run_shell_command", "shell", "execute_command", "terminal"}:
        return tool_input
    out = dict(tool_input)
    for key in _SHELL_COMMAND_KEYS:
        val = out.get(key)
        if isinstance(val, str) and not any(ch in val for ch in "$`*?[~{"):
            # Quoting changes the meaning of expansions and globs, so only fold commands that have none.
            try:
                out[key] = ["tokens", *shlex.split(val)]
            except ValueError:
                pass
    return out


def _hash_args(tool_name: str, tool_input: dict) -> str:
    canonical = json.dumps(
        {"tool": tool_name.lower(), "input": _canonical_input(tool_name, tool_input)}, sort_keys=True, default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def evaluate_pre_tool_loop(
    event: HookEvent,
    store: StateStore,
    config: HookBrakeConfig,
    git_hash: str | None = None,
) -> Tuple[LoopDecision, str, str, str]:
    """
    Evaluate whether the incoming PreToolUse call continues a stalled loop.
    Returns (LoopDecision, args_hash, git_hash, target_key).
    """
    resolved_git = git_hash if git_hash is not None else compute_git_state_hash(event.cwd)
    args_hash = _hash_args(event.tool_name, event.tool_input)
    target_key = _normalize_target_key(event)
    tool_lower = event.tool_name.strip().lower()

    recent = store.recent_calls(event.session_id, limit=max(12, READONLY_POLL_LIMIT + 2))

    # 1. Consecutive identical retry loop in the same working-tree state
    consec_same = 0
    for rec in reversed(recent):
        if rec.tool_name.lower() == tool_lower and rec.args_hash == args_hash and rec.git_hash == resolved_git:
            consec_same += 1
        else:
            break

    retry_limit = max(1, config.max_identical_retries - 1)
    if _is_readonly_poll(event):
        retry_limit = max(retry_limit, READONLY_POLL_LIMIT - 1)
    if consec_same >= retry_limit:
        return (
            LoopDecision(
                allowed=False,
                loop_type="identical_retry_loop",
                target_key=target_key,
                reason=(
                    f"[hookbrake:loop-breaker] Blocked {target_key}: executed {consec_same + 1} identical times "
                    f"with zero workspace changes (git_state={resolved_git}). "
                    "Change your approach or inspect a different file before retrying."
                ),
            ),
            args_hash,
            resolved_git,
            target_key,
        )

    # 2. Unchanged file read-thrash (even when interleaved with other tool calls)
    if tool_lower in _READ_TOOLS:
        same_reads = sum(
            1
            for rec in recent
            if rec.tool_name.lower() in _READ_TOOLS and rec.args_hash == args_hash and rec.git_hash == resolved_git
        )
        if same_reads >= max(1, config.max_unchanged_rereads - 1):
            return (
                LoopDecision(
                    allowed=False,
                    loop_type="read_thrash",
                    target_key=target_key,
                    reason=(
                        f"[hookbrake:read-thrash] Blocked {target_key}: file has already been read {same_reads} times "
                        f"in this session without modification (git_state={resolved_git}). Use prior context."
                    ),
                ),
                args_hash,
                resolved_git,
                target_key,
            )

    # 3. A <-> B ping-pong cycle across unchanged workspace (excluding intentional file edits)
    if tool_lower not in _WRITE_TOOLS and len(recent) >= config.max_ping_pong_cycles - 1:
        window = recent[-(config.max_ping_pong_cycles - 1) :]
        # Pattern: [B, A, B] followed by incoming A -> A <-> B cycle in same git state
        if (
            len(window) >= 3
            and window[-2].args_hash == args_hash
            and window[-1].args_hash != args_hash
            and len({r.args_hash for r in window[-3:]}) == 2
            and len({r.git_hash for r in window[-3:]} | {resolved_git}) == 1
        ):
            return (
                LoopDecision(
                    allowed=False,
                    loop_type="ping_pong_cycle",
                    target_key=target_key,
                    reason=(
                        f"[hookbrake:ping-pong] Blocked alternating A<->B cycle involving {target_key} "
                        f"with unchanged git state ({resolved_git}). Summarize findings and break the cycle."
                    ),
                ),
                args_hash,
                resolved_git,
                target_key,
            )

    return LoopDecision(allowed=True, target_key=target_key), args_hash, resolved_git, target_key


def check_loop_breaker(event: HookEvent, store: StateStore, config: HookBrakeConfig) -> LoopDecision:
    """Check loop state and record allowed calls in the StateStore."""
    decision, args_hash, git_hash, target_key = evaluate_pre_tool_loop(event, store, config)
    if decision.allowed:
        store.record_call(
            session_id=event.session_id,
            tool_name=event.tool_name,
            args_hash=args_hash,
            git_hash=git_hash,
            target_key=target_key,
        )
    else:
        store.record_metric(
            session_id=event.session_id,
            event_type="loop_blocked",
            reason=decision.loop_type,
        )
    return decision
