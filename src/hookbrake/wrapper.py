"""Universal shell/command wrapper enforcing HookBrake guardrails for any agent or workflow."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from .adapters import HarnessType, HookEvent
from .circuit_breaker import check_loop_breaker
from .state import compute_git_state_hash
from .compactor import compact_output
from .config import HookBrakeConfig, load_config
from .firewall import check_pre_tool_firewall
from .redactor import redact_secrets
from .state import StateStore


def run_wrapped_command(
    cmd: List[str],
    session_id: str = "wrap",
    cwd: Optional[str] = None,
    compact: bool = True,
    redact: bool = True,
    threshold: Optional[int] = None,
    config: Optional[HookBrakeConfig] = None,
) -> int:
    """
    Execute an arbitrary command guarded by PreToolUse firewall + loop breaker
    and PostToolUse secret redactor + failure-preserving output compactor.
    """
    if not cmd:
        sys.stderr.write("Error: No command specified. Usage: hookbrake wrap -- <command> [args...]\n")
        return 1

    resolved_cwd = cwd or os.getcwd()
    cfg = config or load_config(resolved_cwd)
    if threshold is not None:
        cfg.compact_threshold_chars = threshold
    try:
        store = StateStore(cfg.db_path)
    except Exception as exc:
        sys.stderr.write(f"[hookbrake] Error: cannot open state store at '{cfg.db_path}': {exc}\n")
        return 1

    cmd_str = subprocess.list2cmdline(cmd) if os.name == "nt" else " ".join(cmd)
    event = HookEvent(
        harness=HarnessType.GENERIC,
        phase="pre_tool",
        session_id=session_id,
        tool_name="Bash",
        tool_input={"command": cmd_str},
        cwd=resolved_cwd,
    )

    fw = check_pre_tool_firewall(event, cfg)
    if not fw.allowed:
        store.record_metric(session_id, "firewall_blocked", reason=fw.rule_id)
        sys.stderr.write(fw.reason + "\n")
        return 2

    loop = check_loop_breaker(event, store, cfg)
    if not loop.allowed:
        sys.stderr.write(loop.reason + "\n")
        return 2

    try:
        proc = subprocess.run(
            cmd,
            cwd=resolved_cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        sys.stderr.write(f"Error: Command not found: '{cmd[0]}'\n")
        return 127

    parts = [p for p in (proc.stdout, proc.stderr) if p]
    combined = "\n".join(parts)

    secrets_count = 0
    if redact and cfg.redact_secrets and combined:
        red = redact_secrets(combined, strict=cfg.strict_policy)
        combined = red.text
        secrets_count = red.count
        if secrets_count > 0:
            sys.stderr.write(
                f"[hookbrake] Redacted {secrets_count} secret(s) ({', '.join(red.types_found)}) from wrapped output.\n"
            )

    chars_saved = 0
    strategy = "passthrough"
    if compact and combined:
        comp = compact_output(
            combined,
            threshold_chars=cfg.compact_threshold_chars,
            min_input_chars=cfg.compact_min_input_chars,
            artifacts_dir=cfg.artifacts_dir,
        )
        combined = comp.text
        chars_saved = comp.chars_saved
        strategy = comp.strategy

    store.attach_post_result(
        session_id=session_id,
        tool_name="Bash",
        output_hash=str(hash(combined)),
        is_error=(proc.returncode != 0),
        git_hash=compute_git_state_hash(resolved_cwd),
        outcome="success" if proc.returncode == 0 else "failure",
        call_id=loop.call_id,
    )
    if secrets_count > 0 or chars_saved > 0:
        store.record_metric(
            session_id=session_id,
            event_type="post_processed",
            chars_saved=chars_saved,
            secrets_redacted=secrets_count,
            reason=strategy,
        )

    if combined:
        sys.stdout.write(combined if combined.endswith("\n") else combined + "\n")

    return proc.returncode
