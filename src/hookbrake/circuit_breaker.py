"""Git-aware stateful circuit-breaker to stop stalled zero-progress agent loops."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from dataclasses import dataclass
from typing import List, Tuple

from .adapters import SHELL_TOOLS, HookEvent
from .config import HookBrakeConfig
from .state import StateStore, compute_git_state_hash

_READ_TOOLS = {"read", "read_file", "view_file"}
_WRITE_TOOLS = {"write", "edit", "multiedit", "write_to_file", "replace_file_content", "multi_replace_file_content"}


# Repeating a read-only local git inspection (waiting for CI, a deploy or another process) is legitimate, so it gets a
# higher identical-repeat limit than other commands. Anything with shell operators, redirects or substitution is not
# treated as read-only. Mutating or failing commands keep the normal limit (config.max_identical_retries).
READONLY_POLL_LIMIT = 20
# Outcome-aware limits for an identical command in an unchanged tree:
# - The loop is judged by the trailing run of calls whose outcome is not a verified success (failure or unknown). Two of
#   those in a row block the third call, as before. A verified success (exit 0 seen by HookBrake) ends that run, so a
#   passing re-run after failures is allowed: re-running a test to check for flakiness is not a failure loop.
# - Whatever the outcomes, the TOTAL identical streak is capped at max(SUCCESS_REPEAT_LIMIT, max_identical_retries)
#   calls, so alternating or always-passing repeats are bounded too and a user-set higher limit is never undercut.
SUCCESS_REPEAT_LIMIT = READONLY_POLL_LIMIT
_READONLY_GIT = re.compile(
    r"^git(?:\s+-C\s+(?:\"[^\"]*\"|'[^']*'|[^\s\"']\S*))?\s+(?:"
    r"(?:status|log|diff|show|rev-parse|ls-files|describe)(?:\s+(?:--?[A-Za-z][\w-]*(?:=[\w./:@^~-]+)?|[\w./:@^~-]+))*"
    r"|remote\s+-v"
    r"|branch(?:\s+(?:--list|-a|-r|-v|-vv))*"
    r")\s*$"
)


# Read-only status commands that agents poll while waiting for CI, a rollout or a container. Matching is a positive
# allowlist: a command is a poll only if its subcommand and EVERY flag are listed here. Each list was taken from the
# vendor's current reference (cli.github.com/manual, kubernetes.io kubectl reference, docs.docker.com CLI reference)
# and keeps only flags that select or format what is shown. Anything else (browser, watch, follow, raw API, file or
# credential flags, -o/--output, global flags) is not a poll and counts toward the normal 3-call retry stop.
# flag -> takes a value
_KUBECTL_OUTPUTS = frozenset({"wide", "name", "json", "yaml"})  # not jsonpath/go-template/custom-columns
_GH_JSON = {"--json": True, "-q": True, "--jq": True}
_POLL_COMMANDS = {
    ("gh", "run", "view"): {**_GH_JSON, "-a": True, "--attempt": True, "-j": True, "--job": True, "--exit-status": False,
                            "-v": False, "--verbose": False, "--log": False, "--log-failed": False},
    ("gh", "run", "list"): {**_GH_JSON, "-a": False, "--all": False, "-b": True, "--branch": True, "-c": True,
                            "--commit": True, "--created": True, "-e": True, "--event": True, "-L": True, "--limit": True,
                            "-s": True, "--status": True, "-u": True, "--user": True, "--workflow": True},
    ("gh", "pr", "checks"): {**_GH_JSON, "--required": False},
    ("gh", "pr", "status"): {**_GH_JSON, "-c": False, "--conflict-status": False},
    ("gh", "pr", "view"): {**_GH_JSON, "-c": False, "--comments": False},
    ("gh", "pr", "list"): {**_GH_JSON, "-a": True, "--assignee": True, "-A": True, "--author": True, "-B": True,
                           "--base": True, "-d": False, "--draft": False, "-H": True, "--head": True, "-l": True,
                           "--label": True, "-L": True, "--limit": True, "-S": True, "--search": True, "-s": True,
                           "--state": True},
    ("gh", "issue", "view"): {**_GH_JSON, "-c": False, "--comments": False},
    ("gh", "issue", "list"): {**_GH_JSON, "-a": True, "--assignee": True, "-A": True, "--author": True, "-l": True,
                              "--label": True, "-L": True, "--limit": True, "-S": True, "--search": True,
                              "-s": True, "--state": True},
    ("kubectl", "get"): {"-A": False, "--all-namespaces": False, "-n": True, "--namespace": True, "-l": True,
                         "--selector": True, "--field-selector": True, "--ignore-not-found": False,
                         "--no-headers": False, "--show-kind": False, "--show-labels": False, "--sort-by": True,
                         "-o": _KUBECTL_OUTPUTS, "--output": _KUBECTL_OUTPUTS},
    ("kubectl", "describe"): {"-A": False, "--all-namespaces": False, "-n": True, "--namespace": True, "-l": True,
                              "--selector": True, "--show-events": False},
    ("docker", "ps"): {"-a": False, "--all": False, "-q": False, "--quiet": False, "--no-trunc": False,
                       "-f": True, "--filter": True, "-s": False, "--size": False},
    ("docker", "images"): {"-a": False, "--all": False, "-q": False, "--quiet": False, "--no-trunc": False,
                           "--digests": False, "-f": True, "--filter": True},
    ("docker", "compose", "ps"): {"-a": False, "--all": False, "-q": False, "--quiet": False, "--no-trunc": False,
                                  "--services": False, "--status": True, "--filter": True},
}
_PLAIN_TOKEN = re.compile(r"^[\w./:@^~,=+-]+$")


def _is_status_poll(cmd: str) -> bool:
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return False
    for key, flags in _POLL_COMMANDS.items():
        n = len(key)
        if tuple(tokens[:n]) != key:
            continue
        rest = tokens[n:]
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok.startswith("-"):
                name, eq, val = tok.partition("=")
                if name not in flags:
                    return False
                allowed = flags[name]
                if allowed:
                    if not eq:
                        i += 1
                        if i >= len(rest) or rest[i].startswith("-"):
                            return False
                        val = rest[i]
                    if not _PLAIN_TOKEN.match(val):
                        return False
                    if isinstance(allowed, frozenset) and val not in allowed:
                        return False
                elif eq:
                    return False
            elif not _PLAIN_TOKEN.match(tok):
                return False
            i += 1
        return True
    return False


def _matches_user_poll_prefix(cmd: str, prefixes: list) -> bool:
    """Literal token-prefix match against the user's own readonly_poll_commands (global config only)."""
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return False
    for pref in prefixes:
        try:
            ptoks = shlex.split(pref)
        except ValueError:
            continue
        if ptoks and tokens[: len(ptoks)] == ptoks:
            return True
    return False


def _is_readonly_poll(event: HookEvent, config: HookBrakeConfig | None = None) -> bool:
    if event.tool_name.strip().lower() not in SHELL_TOOLS:
        return False
    cmd = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "").strip()
    if not cmd or len(cmd) > 300 or re.search(r"[;&|<>`$()\n\\]", cmd):
        return False
    if _is_status_poll(cmd):
        return True
    if re.search(r"\s--output(?:=|\s)|\s-o\s|\s--ext-diff|\s--textconv", cmd):
        return False
    if _READONLY_GIT.match(cmd):
        return True
    if config is not None and config.readonly_poll_commands and _matches_user_poll_prefix(cmd, config.readonly_poll_commands):
        return True
    return False


@dataclass
class LoopDecision:
    allowed: bool
    reason: str = ""
    loop_type: str = ""
    target_key: str = ""
    call_id: int | None = None  # row id of the recorded call, when the call was allowed and recorded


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
    if tool_name.strip().lower() not in SHELL_TOOLS:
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

    # The history window must be longer than the largest streak limit, or a limit above it could never be reached.
    history = max(12, READONLY_POLL_LIMIT + 2, config.max_identical_retries + 2)
    recent = store.recent_calls(event.session_id, limit=history)

    # 1. Consecutive identical retry loop in the same working-tree state
    # Each earlier call must have LEFT the tree in the state the next call found it in. Using the post-run fingerprint
    # means a command's own outputs (logs, caches) are not counted as progress; only changes made between calls are.
    consec_same = 0
    unproven_run = 0  # trailing identical calls without a verified success
    unproven_unknown = 0  # of those, the ones whose outcome HookBrake never observed
    failing_outputs: List[str] = []
    run_open = True
    next_pre = resolved_git
    for rec in reversed(recent):
        settled = rec.post_git_hash or rec.git_hash
        if rec.tool_name.lower() == tool_lower and rec.args_hash == args_hash and settled == next_pre:
            consec_same += 1
            # A call counts as a proven success when the wrapper saw exit 0, or when the post phase saw the tool's
            # result and it reported no error (the hook path). A call whose post phase never ran stays unproven.
            # Only a host-reported success counts. The old second clause treated "a post result was recorded and it
            # was not flagged as an error" as a success, so a call whose outcome was never observed was credited and
            # the repeat went uncounted (finding B4). Unknown stays unproven, which is the conservative direction the
            # outcome tests already pin: repeats still count against the limit.
            proven_success = rec.outcome == "success"
            if run_open and not proven_success:
                unproven_run += 1
                if rec.outcome not in ("success", "failure"):
                    unproven_unknown += 1
                failing_outputs.append(rec.output_hash or "")
            else:
                run_open = False
            next_pre = rec.git_hash
        else:
            break

    retry_limit = max(1, config.max_identical_retries - 1)
    if _is_readonly_poll(event, config):
        retry_limit = max(retry_limit, READONLY_POLL_LIMIT - 1)
    # A genuine loop repeats the SAME failure. If any attempt in the trailing run ended with different output, the
    # command was making progress (a different error, a shorter traceback) and is not blocked on this rule.
    same_failure = len({h for h in failing_outputs if h}) <= 1
    if (unproven_run >= retry_limit and same_failure) or consec_same >= max(SUCCESS_REPEAT_LIMIT, config.max_identical_retries) - 1:
        # HB-06: the block must say what it actually knows. An outcome HookBrake never observed is not a proven
        # failure, and a workspace state it could not read is not proof that nothing changed - a legitimate retry
        # after a dependency change the fingerprint cannot see looks the same as a stall.
        if unproven_unknown:
            outcome_note = (f" {unproven_unknown} of those calls had no observed exit status, so this may be "
                            f"legitimate work HookBrake could not see rather than a stall.")
        elif failing_outputs:
            outcome_note = " Each of those calls ended in a failure."
        else:
            outcome_note = ""
        if str(resolved_git).startswith("unknown-"):
            state_note = (" The workspace state could not be read, so a change between the calls cannot be ruled "
                          "out.")
        else:
            state_note = ""
        return (
            LoopDecision(
                allowed=False,
                loop_type="identical_retry_loop",
                target_key=target_key,
                reason=(
                    f"[hookbrake:loop-breaker] Blocked {target_key}: executed {consec_same + 1} identical times "
                    f"with no observed workspace change (git_state={resolved_git}).{outcome_note}{state_note} "
                    "Change your approach or inspect a different file before retrying. If this is legitimate "
                    f"repeated work, raise max_identical_retries in ~/.hookbrake/config.toml (now "
                    f"{config.max_identical_retries})."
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


_RETRIEVAL_RX = re.compile(r"artifacts/|hookbrake retrieve")


def check_loop_breaker(event: HookEvent, store: StateStore, config: HookBrakeConfig) -> LoopDecision:
    """Check loop state and record allowed calls in the StateStore."""
    decision, args_hash, git_hash, target_key = evaluate_pre_tool_loop(event, store, config)
    # An artifact retrieval is the tool call a compaction caused. Counted on every path, blocked or not, so the
    # retrieval frequency the net-benefit controller measures has an unbiased denominator.
    try:
        command = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
        if command and _RETRIEVAL_RX.search(command):
            store.record_metric(session_id=event.session_id, event_type="artifact_retrieval",
                                decision="allowed" if decision.allowed else "blocked", reason=command[:200])
    except Exception:
        pass
    if decision.allowed:
        call_id = store.record_call(
            session_id=event.session_id,
            tool_name=event.tool_name,
            args_hash=args_hash,
            git_hash=git_hash,
            target_key=target_key,
        )
        decision.call_id = call_id
    else:
        store.record_metric(
            session_id=event.session_id,
            event_type="loop_blocked",
            chars_saved=store.last_output_chars(event.session_id, target_key),
            reason=decision.loop_type,
        )
    return decision
