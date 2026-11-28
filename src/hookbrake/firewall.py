"""PreToolUse blast-radius firewall, exfiltration blocker, and test-integrity guard."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Tuple

from .adapters import HookEvent
from .config import HookBrakeConfig

_SHELL_TOOLS = {"bash", "run_command", "run_shell_command", "shell", "execute_command", "terminal"}
_WRITE_TOOLS = {"write", "edit", "multiedit", "replace", "write_file", "write_to_file", "replace_file_content", "multi_replace_file_content"}
_READ_TOOLS = {"read", "read_file", "view_file"}

_CATASTROPHIC_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "destructive-rm",
        re.compile(r"\brm\s+(?:-[a-zA-Z]*[rf][a-zA-Z]*\s+)+(?:/|~|\$HOME|\$USERPROFILE|\*|\.\.)(?:\s|$|/)"),
        "Recursive force-delete targeting root, home, parent, or wildcard path.",
    ),
    (
        "destructive-powershell-rm",
        re.compile(r"\bRemove-Item\b[^\n]*-(?:Recurse|Force)\b[^\n]*(?:[A-Za-z]:\\|~|\$HOME|\*)", re.IGNORECASE),
        "Recursive force-delete via PowerShell Remove-Item on drive/home/wildcard path.",
    ),
    (
        "fork-bomb",
        re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
        "Fork bomb pattern detected.",
    ),
    (
        "pipe-to-shell",
        re.compile(r"\b(?:curl|wget|iwr|irm)\b[^\n|]*\|\s*(?:sh|bash|zsh|pwsh|powershell|python\d?)\b", re.IGNORECASE),
        "Unverified remote payload piped directly into shell/interpreter.",
    ),
    (
        "raw-disk-write",
        re.compile(r"\b(?:dd\s+.*of=/dev/(?:sd|nvme|disk|hd)|mkfs(?:\.[a-z0-9]+)?\s+/dev/)"),
        "Direct block device overwrite or filesystem format command.",
    ),
    (
        "force-push-primary",
        re.compile(r"\bgit\s+push\b[^\n]*(?:--force|-f)\b[^\n]*\b(?:main|master)\b"),
        "Force-push against primary branch (main/master).",
    ),
]

_EXFIL_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "secret-file-shell-read",
        re.compile(
            r"\b(?:cat|head|tail|less|more|sed|awk|grep|rg|type|Get-Content|gc)\b[^\n]*"
            r"(?:^|[\s\"'/\\])(?:\.env\b(?!\.example|\.sample|\.template)|\.ssh[\\/]id_(?:rsa|ed25519|ecdsa)|\.aws[\\/]credentials|\.pypirc|\.netrc)",
            re.IGNORECASE,
        ),
        "Direct shell read of sensitive credential file (.env, SSH private key, AWS/PyPI credentials).",
    ),
    (
        "secret-file-exfil",
        re.compile(
            r"(?:\.env\b(?!\.example|\.sample|\.template)|\.ssh/id_(?:rsa|ed25519|ecdsa)|\.aws/credentials|\.pypirc|\.netrc)"
            r"[^\n]*(?:\||curl|wget|nc\b|scp\b|rsync\b|python)"
        ),
        "Potential credential file exfiltration via network or script pipeline.",
    ),
    (
        "network-credential-upload",
        re.compile(r"\b(?:curl|wget)\b[^\n]*(?:-d\s*@|-F\s*[^=]+=@|--data[^\s]*\s+@)[^\n]*(?:\.env|\.ssh|\.aws|\.pypirc)"),
        "Attempted HTTP upload of sensitive credential file.",
    ),
]

_SENSITIVE_PATH_PATTERN = re.compile(
    r"(?:^|[\\/])(?:\.env(?!\.(?:example|sample|template))|\.pypirc|\.netrc|\.aws[\\/]credentials|\.ssh[\\/]id_(?:rsa|ed25519|ecdsa))$",
    re.IGNORECASE,
)

_SELF_PROTECTION_PATTERN = re.compile(
    r"(?:^|[\\/])(?:\.claude[\\/](?:hooks|settings\.json)|\.hookbrake[\\/]|hookbrake\.toml$)",
    re.IGNORECASE,
)

_TEST_FILE_PATTERN = re.compile(r"(?:^|[\\/])(?:test_[^\\/]+\.py|[^\\/]+_test\.py|[^\\/]+\.(?:test|spec)\.[jt]sx?)$", re.IGNORECASE)

_TEST_TAMPER_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "test-skip-added",
        re.compile(r"@(?:pytest\.mark\.skip|unittest\.skip)|\b(?:it|test|describe)\.skip\s*\("),
        "Added skip decorator/marker to test case instead of fixing behavior.",
    ),
    (
        "swallowed-exception-pass",
        re.compile(r"\bexcept(?:\s+Exception)?\s*:\s*(?:\n\s+)?pass\b"),
        "Broad exception swallowing (`except: pass`) inside test file.",
    ),
    (
        "tautological-assert",
        re.compile(r"\bassert\s+True\b"),
        "Tautological `assert True` detected in test file.",
    ),
]


@dataclass
class FirewallResult:
    allowed: bool
    action: str  # "allow", "deny", "warn"
    reason: str = ""
    rule_id: str = ""


def _extract_target_path(tool_input: dict) -> str:
    for key in ("file_path", "path", "TargetFile", "target_file", "filename"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def _extract_written_text(tool_input: dict) -> str:
    parts = []
    for key in ("content", "new_string", "ReplacementContent", "CodeContent"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            parts.append(val)
    edits = tool_input.get("edits") or tool_input.get("ReplacementChunks")
    if isinstance(edits, list):
        for item in edits:
            if isinstance(item, dict):
                for k in ("new_string", "ReplacementContent"):
                    if isinstance(item.get(k), str):
                        parts.append(item[k])
    return "\n".join(parts)


def check_pre_tool_firewall(event: HookEvent, config: HookBrakeConfig) -> FirewallResult:
    """Inspect a PreToolUse event against safety, exfiltration, and test-integrity rules."""
    tool = event.tool_name.strip().lower()

    if tool in _SHELL_TOOLS:
        cmd = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
        if config.block_destructive_commands:
            for rule_id, pat, msg in _CATASTROPHIC_SHELL_RULES:
                if pat.search(cmd):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg}", rule_id)
        if config.block_exfiltration:
            for rule_id, pat, msg in _EXFIL_SHELL_RULES:
                if pat.search(cmd):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg}", rule_id)
        for idx, raw_pat in enumerate(config.custom_block_patterns):
            if re.search(raw_pat, cmd):
                return FirewallResult(
                    False,
                    "deny",
                    f"[hookbrake:custom-{idx}] Command matched custom block pattern '{raw_pat}'.",
                    f"custom-{idx}",
                )

    path = _extract_target_path(event.tool_input)
    if path:
        norm_path = os.path.normpath(path)
        if tool in _READ_TOOLS and config.block_exfiltration and _SENSITIVE_PATH_PATTERN.search(norm_path):
            return FirewallResult(
                False,
                "deny",
                f"[hookbrake:sensitive-read] Blocked read of credential file '{path}' to prevent key leakage into LLM logs.",
                "sensitive-read",
            )

        if tool in _WRITE_TOOLS:
            if _SELF_PROTECTION_PATTERN.search(norm_path):
                return FirewallResult(
                    False,
                    "deny",
                    f"[hookbrake:self-protect] Blocked modification of hook/policy configuration '{path}'.",
                    "self-protect",
                )
            if config.check_test_tampering and _TEST_FILE_PATTERN.search(norm_path):
                written = _extract_written_text(event.tool_input)
                for rule_id, pat, msg in _TEST_TAMPER_RULES:
                    if pat.search(written):
                        action = "deny" if config.strict_tests else "warn"
                        allowed = action != "deny"
                        return FirewallResult(allowed, action, f"[hookbrake:{rule_id}] {msg}", rule_id)

    return FirewallResult(True, "allow")
