"""Shared guard rails for optional features: each one is switchable and fail-safe.

A feature that raises is skipped, the command goes on, and one note is written to stderr
and (best effort) to the metrics table. HOOKBRAKE_DISABLE="caps,package" switches features
off from the environment without touching any config file.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Callable, Optional, TypeVar

T = TypeVar("T")

FEATURES = ("caps", "package", "mcp-cost", "latency", "style", "agent-tools", "injection", "mcp-vet", "log", "firewall-ext", "reasoning", "project-report", "secret-scan", "budget", "ratelimit", "shapes", "shim")


def feature_disabled(name: str) -> bool:
    raw = os.environ.get("HOOKBRAKE_DISABLE", "")
    parts = {p.strip().lower() for p in raw.replace(";", ",").split(",") if p.strip()}
    return name.lower() in parts or "all" in parts


def run_feature(name: str, fn: Callable[[], T], default: T, store: Optional[Any] = None, session_id: str = "") -> T:
    """Run an optional feature. On any error return `default` and leave a logged note; never raise."""
    if feature_disabled(name):
        return default
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - the whole point is that a feature bug cannot stop the command
        try:
            # Only the class name is model-visible: an exception message can carry the very input the
            # redactor is meant to hide (audit finding C6).
            sys.stderr.write(f"[hookbrake] feature '{name}' skipped after an internal error ({exc.__class__.__name__}).\n")
        except Exception:
            pass
        if store is not None:
            try:
                store.record_metric(session_id, "feature_error", reason=name)
            except Exception:
                pass
        return default
