"""
HookBrake: Runtime circuit-breaker, secret redactor, output compactor,
and session waste auditor for AI coding agents.
"""

__version__ = "0.5.8.dev0"

_LAZY = {
    "HookBrakeConfig": "config", "load_config": "config",
    "HookEvent": "adapters", "HarnessType": "adapters", "parse_hook_event": "adapters", "format_hook_decision": "adapters",
    "FirewallResult": "firewall", "check_pre_tool_firewall": "firewall",
    "LoopDecision": "circuit_breaker", "check_loop_breaker": "circuit_breaker",
    "RedactionResult": "redactor", "redact_secrets": "redactor",
    "CompactionResult": "compactor", "compact_output": "compactor",
    "AuditReport": "audit", "audit_sessions": "audit",
    "run_wrapped_command": "wrapper",
}


def __getattr__(name):
    """Import public names on first use so `hookbrake hook` does not load every module."""
    mod = _LAZY.get(name)
    if mod is None:
        raise AttributeError(f"module 'hookbrake' has no attribute {name!r}")
    import importlib

    value = getattr(importlib.import_module(f".{mod}", __name__), name)
    globals()[name] = value
    return value



__all__ = [
    "__version__",
    "HookBrakeConfig",
    "load_config",
    "HookEvent",
    "HarnessType",
    "parse_hook_event",
    "format_hook_decision",
    "FirewallResult",
    "check_pre_tool_firewall",
    "LoopDecision",
    "check_loop_breaker",
    "RedactionResult",
    "redact_secrets",
    "CompactionResult",
    "compact_output",
    "AuditReport",
    "audit_sessions",
    "run_wrapped_command",
]
