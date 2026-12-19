"""Optional rate-limit warning.

Two tripwires, both warn-only and at most once per session each:

1. Output signal (post_tool): the tool output itself says the API rejected work -
   HTTP 429, "rate limit", "too many requests", "quota exceeded", "retry-after",
   throttling. Agents tend to answer a 429 by retrying immediately, which burns
   quota and tokens. The warning tells the model to back off instead.
2. Hammering (pre_tool): the same call repeated inside a short window (default:
   3rd identical call within 60s) - the pattern that trips rate limits. It runs
   before the loop breaker and is prepended to the breaker's block when both fire.

Off by default; fail-safe like every optional feature; HOOKBRAKE_DISABLE=ratelimit
turns it off alone.
"""

from __future__ import annotations

import re
import time
from typing import Optional

from .adapters import HookEvent
from .config import HookBrakeConfig
from .state import StateStore

_OUT_EVENT = "ratelimit_output_warned"
_REPEAT_EVENT = "ratelimit_repeat_warned"

# Audit finding C9: `\b429\b` matched `rows = 429`, and `rate.?limit` matched the identifier
# `rate_limit_warning: bool = False`. Both fired on ordinary source text, and a warning that fires on source text
# trains the reader to ignore it. The signals now need the shape of a rejection: an HTTP status line, a status code
# field, or the phrase itself as words rather than as part of an identifier.
_PATTERNS = [
    (re.compile(r"\b(?:HTTP(?:/\d(?:\.\d)?)?|status(?:[ _]code)?)\s*[:=]?\s*429\b", re.I), "HTTP 429"),
    (re.compile(r"\b429\s+Too Many Requests\b", re.I), "429 Too Many Requests"),
    (re.compile(r"(?<![A-Za-z0-9_])rate[ -]limits?(?:ed|ing)?(?![A-Za-z0-9_])", re.I), "rate limit message"),
    (re.compile(r"too many requests", re.I), "too many requests"),
    (re.compile(r"quota exceeded|exceeded your (?:current )?quota", re.I), "quota exceeded"),
    (re.compile(r"retry-after", re.I), "retry-after header"),
    (re.compile(r"throttl", re.I), "throttling message"),
]

OUTPUT_WARNING = (
    "[hookbrake:ratelimit] This output says the API is rate limiting ({signal}). "
    "Do not retry it right away: wait for the suggested delay (or 30-60s), then retry once. "
    "Repeated immediate retries waste tokens and can extend the limit."
)

REPEAT_WARNING = (
    "[hookbrake:ratelimit] This exact call ran {count} times in the last {window}s. "
    "That pattern trips API rate limits. Pause, check why it repeats, and wait before calling again."
)


def scan_output(text: str) -> str:
    """Name of the first rate-limit signal found in the text, else ''."""
    if not text:
        return ""
    for rx, label in _PATTERNS:
        if rx.search(text):
            return label
    return ""


def output_warning(event: HookEvent, store: Optional[StateStore], config: HookBrakeConfig) -> str:
    """Post-tool: one warning per session when tool output shows a rate-limit signal."""
    if not config.rate_limit_warning or store is None:
        return ""
    if store.has_metric(event.session_id, _OUT_EVENT):
        return ""
    signal = scan_output(event.tool_output or "")
    if not signal:
        return ""
    store.record_metric(event.session_id, _OUT_EVENT, reason=signal)
    return OUTPUT_WARNING.format(signal=signal)


def repeat_warning(event: HookEvent, store: Optional[StateStore], config: HookBrakeConfig) -> str:
    """Pre-tool: one warning per session when the same call repeats fast."""
    if not config.rate_limit_warning or store is None:
        return ""
    if store.has_metric(event.session_id, _REPEAT_EVENT):
        return ""
    count = max(1, config.rate_limit_repeat_count)
    window = max(1, config.rate_limit_repeat_window_secs)
    from .circuit_breaker import _hash_args

    try:
        this_hash = _hash_args(event.tool_name, event.tool_input or {})
        recent = store.recent_calls(event.session_id, limit=count + 1)
    except Exception:
        return ""
    now = time.time()
    same = [r for r in recent if r.args_hash == this_hash]
    fresh = [r for r in same if now - r.ts <= window]
    if len(fresh) + 1 < count:  # +1 = the call being made now
        return ""
    store.record_metric(event.session_id, _REPEAT_EVENT, reason=f"{len(fresh) + 1}x in {window}s")
    return REPEAT_WARNING.format(count=len(fresh) + 1, window=window)

