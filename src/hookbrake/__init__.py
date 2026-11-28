"""
HookBrake: Runtime circuit-breaker, secret redactor, output compactor,
and session waste auditor for AI coding agents.
"""

__version__ = "0.3.0"

from .config import HookBrakeConfig, load_config
from .adapters import HookEvent, HarnessType, parse_hook_event, format_hook_decision
from .firewall import FirewallResult, check_pre_tool_firewall
from .circuit_breaker import LoopDecision, check_loop_breaker
from .redactor import RedactionResult, redact_secrets
from .compactor import CompactionResult, compact_output
from .audit import AuditReport, audit_sessions
from .wrapper import run_wrapped_command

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
