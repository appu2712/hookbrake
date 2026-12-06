"""Session caps: total tool calls, wall-clock minutes and identical-call repeats.

Built for subscription plans (ChatGPT/Codex, Claude Max) where there is no API proxy to put a
dollar cap on. All caps are off by default (0). The counts come from the state store HookBrake
already keeps, so no new storage is needed.
"""

from __future__ import annotations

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


def check_caps(event: HookEvent, store: Optional[StateStore], config: HookBrakeConfig) -> CapResult:
    if store is None or not caps_active(config):
        return CapResult()
    steps, first_ts, same = store.session_usage(
        event.session_id,
        _hash_args(event.tool_name, event.tool_input) if event.tool_input else None,
    )
    # The call being checked is about to be step number steps + 1.
    nxt = steps + 1
    if config.session_max_steps:
        limit = config.session_max_steps
        if nxt > limit:
            return _warn_or_deny(config, f"Step cap reached: {steps} tool calls this session (cap {limit}).", True, "step-cap")
        if nxt >= int(limit * WARN_FRACTION) and nxt > 1:
            w = _warn_or_deny(config, f"Step cap nearly reached: call {nxt} of {limit}.", False, "step-cap-warn")
            return w
    if config.session_max_minutes and first_ts:
        minutes = (time.time() - first_ts) / 60.0
        limit_m = config.session_max_minutes
        if minutes >= limit_m:
            return _warn_or_deny(config, f"Time cap reached: session running {minutes:.0f} min (cap {limit_m}).", True, "time-cap")
        if minutes >= limit_m * WARN_FRACTION:
            return _warn_or_deny(config, f"Time cap nearly reached: {minutes:.0f} of {limit_m} min.", False, "time-cap-warn")
    if config.session_max_same_command and same is not None:
        limit_s = config.session_max_same_command
        if same + 1 > limit_s:
            return _warn_or_deny(
                config, f"Repeat cap reached: this exact call was already made {same} times this session (cap {limit_s}).", True, "repeat-cap"
            )
    return CapResult()
