"""Session caps: total tool calls, wall-clock minutes and identical-call repeats.

Built for subscription plans (ChatGPT/Codex, Claude Max) where there is no API proxy to put a
dollar cap on. All caps are off by default (0). The counts come from the state store HookBrake
already keeps, so no new storage is needed.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Optional

from .adapters import HookEvent
from .circuit_breaker import _hash_args
from .config import HookBrakeConfig
from .state import StateStore

WARN_FRACTION = 0.8


@dataclass
class CapResult:
    deny: bool = False
    warn: str = ""
    reason: str = ""


def caps_active(config: HookBrakeConfig) -> bool:
    return bool(config.session_caps_enabled) and bool(
        config.session_max_steps or config.session_max_minutes or config.session_max_same_command
    )


def _warn_or_deny(config: HookBrakeConfig, msg: str, over: bool, rule: str) -> CapResult:
    if over and not config.session_caps_warn_only:
        return CapResult(deny=True, reason=f"[hookbrake:{rule}] {msg} Raise or remove the cap in your HookBrake config to continue.")
    return CapResult(warn=f"[hookbrake:{rule}] {msg}", reason=rule)


def _warn_at(limit: int) -> int:
    """First call that gets the "nearly reached" notice: 80% rounded UP, so a 7-call cap warns at 6."""
    return max(2, math.ceil(limit * WARN_FRACTION))


def check_caps(event: HookEvent, store: Optional[StateStore], config: HookBrakeConfig) -> CapResult:
    """Check every configured cap, then decide once.

    All limits are evaluated before any notice is produced (audit finding C1): a "nearly reached" warning on
    one cap must never mask a breached cap on another. A breach denies (unless warn-only); warnings are
    collected into one bounded notice.
    """
    if store is None or not caps_active(config):
        return CapResult()
    steps, first_ts, same = store.session_usage(
        event.session_id,
        _hash_args(event.tool_name, event.tool_input) if event.tool_input else None,
    )
    # The call being checked is about to be step number steps + 1.
    nxt = steps + 1
    breached = []
    near = []
    if config.session_max_steps:
        limit = config.session_max_steps
        if nxt > limit:
            breached.append(("step-cap", f"Step cap reached: {steps} tool calls this session (cap {limit})."))
        elif nxt >= _warn_at(limit) and nxt > 1:
            near.append(("step-cap-warn", f"Step cap nearly reached: call {nxt} of {limit}."))
    if config.session_max_minutes and first_ts:
        minutes = (time.time() - first_ts) / 60.0
        limit_m = config.session_max_minutes
        if minutes >= limit_m:
            breached.append(("time-cap", f"Time cap reached: session running {minutes:.0f} min (cap {limit_m})."))
        elif minutes >= limit_m * WARN_FRACTION:
            near.append(("time-cap-warn", f"Time cap nearly reached: {minutes:.0f} of {limit_m} min."))
    if config.session_max_same_command and same is not None:
        limit_s = config.session_max_same_command
        if same + 1 > limit_s:
            breached.append(
                ("repeat-cap", f"Repeat cap reached: this exact call was already made {same} times this session (cap {limit_s}).")
            )
    if breached:
        rule, msg = breached[0]
        extra = "".join(f" [hookbrake:{r}] {m}" for r, m in breached[1:])
        return _warn_or_deny(config, msg + extra, True, rule)
    if near:
        rule, msg = near[0]
        extra = "".join(f" [hookbrake:{r}] {m}" for r, m in near[1:])
        return _warn_or_deny(config, msg + extra, False, rule)
    return CapResult()
