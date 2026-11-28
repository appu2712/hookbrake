"""PreToolUse blast-radius firewall, exfiltration blocker, and test-integrity guard."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from typing import List, Tuple

from .adapters import HookEvent
from .config import HookBrakeConfig
from .redactor import redact_secrets

_SHELL_TOOLS = {"bash", "run_command", "run_shell_command", "shell", "execute_command", "terminal"}
_WRITE_TOOLS = {"write", "edit", "multiedit", "replace", "write_file", "write_to_file", "replace_file_content", "multi_replace_file_content"}
_READ_TOOLS = {"read", "read_file", "view_file"}

_PATH_END = r"""(?=$|[\s"'`;|&)>])"""
_SENSITIVE_TARGET = rf"(?:\.env(?:\.(?!example{_PATH_END}|sample{_PATH_END}|template{_PATH_END})[A-Za-z0-9_.-]+)?{_PATH_END}|\.ssh[\\/]id_(?:rsa|ed25519|ecdsa){_PATH_END}|\.aws[\\/]credentials{_PATH_END}|\.pypirc{_PATH_END}|\.netrc{_PATH_END})"

_CATASTROPHIC_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "destructive-rm",
        re.compile(
            r"\brm\s+(?:(?:--(?:recursive|force|no-preserve-root)|--(?=\s)|-[a-zA-Z]*[rfRF][a-zA-Z]*)\s+)+"
            r"[\"']?(?:/|~|\$HOME|\$\{HOME\}|\$USERPROFILE|\$env:USERPROFILE|\*|\.\.)[\"']?(?:\s|$|/|\"|\*(?=[\"']?(?:\s|$|/))|\.\*(?=[\"']?(?:\s|$)))"
        ),
        "Recursive force-delete targeting root, home, parent, or wildcard path.",
    ),
    (
        "destructive-powershell-rm",
        re.compile(
            r"\b(?:Remove-Item|rm|ri|del)\b[^\n]*(?:-(?:Recurse|Force)\b[^\n]*(?:[A-Za-z]:\\|~|\$HOME|\$env:USERPROFILE|\*)|(?:[A-Za-z]:\\|~|\$HOME|\$env:USERPROFILE|\*)[^\n]*-(?:Recurse|Force)\b)",
            re.IGNORECASE,
        ),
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
]

_EXFIL_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "secret-file-shell-read",
        re.compile(
            rf"(?:\b(?:cat|head|tail|less|more|sed|awk|grep|rg|type|Get-Content|gc|base64|xxd|od|strings)\b[^\n]*<\s*|<\s*|\b(?:cat|head|tail|less|more|sed|awk|grep|rg|type|Get-Content|gc|base64|xxd|od|strings)\b[^\n]*[\s\"'/\\]){_SENSITIVE_TARGET}",
            re.IGNORECASE,
        ),
        "Direct shell read/encoding of sensitive credential file (.env, SSH private key, AWS/PyPI credentials).",
    ),
    (
        "inline-interpreter-secret-read",
        re.compile(
            rf"\b(?:python\d*|node|ruby|perl|php)\b[^\n]*(?:-c|-e)\b[^\n]*{_SENSITIVE_TARGET}",
            re.IGNORECASE,
        ),
        "Inline interpreter snippet accessing sensitive credential file.",
    ),
    (
        "secret-file-exfil",
        re.compile(
            rf"{_SENSITIVE_TARGET}[^\n]*(?:\||curl|wget|nc\b|scp\b|rsync\b|python)"
            rf"|\b(?:scp|rsync|curl|wget|nc)\b[^\n]*{_SENSITIVE_TARGET}",
            re.IGNORECASE,
        ),
        "Potential credential file exfiltration via network or script pipeline.",
    ),
    (
        "network-credential-upload",
        re.compile(rf"\b(?:curl|wget)\b[^\n]*(?:-d\s*@|-F\s*[^=]+=@|--data[^\s]*\s+@)[^\n]*{_SENSITIVE_TARGET}", re.IGNORECASE),
        "Attempted HTTP upload of sensitive credential file.",
    ),
]

_SENSITIVE_PATH_PATTERN = re.compile(
    r"(?:^|[\\/])(?:\.env(?:\.(?!example$|sample$|template$)[A-Za-z0-9_.-]+)?|\.pypirc|\.netrc|\.aws[\\/]credentials|\.ssh[\\/]id_(?:rsa|ed25519|ecdsa))$",
    re.IGNORECASE,
)

_SELF_PROTECTION_PATTERN = re.compile(
    r"(?:^|[\\/])(?:\.claude[\\/](?:hooks|settings\.json)|\.gemini[\\/]settings\.json|\.cursor[\\/]hooks\.json|\.hookbrake[\\/]|hookbrake\.toml$)",
    re.IGNORECASE,
)

_TEST_FILE_PATTERN = re.compile(
    r"(?:^|[\\/])(?:tests?[\\/][^\\/]+\.(?:py|[jt]sx?)|test_[^\\/]+\.py|[^\\/]+_test\.py|[^\\/]+\.(?:test|spec)\.[jt]sx?)$",
    re.IGNORECASE,
)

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
        re.compile(r"\bassert\s+(?:True|not\s+False|1\s*==\s*1)\b"),
        "Tautological assertion (`assert True` / `assert 1 == 1`) detected in test file.",
    ),
    (
        "commented-assertion",
        re.compile(r"(?:^|\n)\s*(?:#|//)\s*(?:assert\b|self\.assert|expect\s*\()"),
        "Commented-out test assertion detected in test file.",
    ),
]

_ASSERTION_PATTERN = re.compile(r"(?m)^\s*(?:assert\b|self\.assert\w*\s*\(|expect\s*\()")


@dataclass
class FirewallResult:
    allowed: bool
    action: str  # "allow", "deny", "warn"
    reason: str = ""
    rule_id: str = ""


_GIT_ARG = r"(?:\"[^\"]*\"|'[^']*'|\S+)"
_GIT_RECORD_PATTERN = re.compile(
    r"\bgit\s+(?:(?:-[Cc]|--git-dir|--work-tree|--namespace|--exec-path|--super-prefix|--config-env)\s+" + _GIT_ARG + r"\s+|-\S+\s+)*(?:commit|tag)\b"
)


def _normalize_shell_cmd(cmd: str) -> str:
    return re.sub(r"\\\r?\n", " ", cmd)


def _check_force_push_primary(cmd: str) -> bool:
    if not re.search(r"\bgit\s+push\b", cmd):
        return False
    # Check --force (not --force-with-lease) or -f or +main/+master refspec
    tokens = [t for t in re.split(r"[\s'\"`;|&()]+", cmd) if t]
    has_force_flag = any(
        tok in ("--force", "-f") or (tok.startswith("-") and not tok.startswith("--") and "f" in tok[1:])
        for tok in tokens
    )
    has_plus_primary = any(re.fullmatch(r"\+(?:refs/heads/)?(?:main|master)", tok) for tok in tokens)
    targets_primary = any(
        re.fullmatch(r"(?:refs/heads/)?(?:main|master)", tok) or tok.endswith(":main") or tok.endswith(":master")
        for tok in tokens
    )
    return has_plus_primary or (has_force_flag and targets_primary)


def _extract_target_path(tool_input: dict) -> str:
    for key in ("file_path", "path", "TargetFile", "target_file", "filename"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def _extract_old_and_new_text(tool_input: dict) -> Tuple[str, str]:
    old_parts: List[str] = []
    new_parts: List[str] = []
    for k in ("old_string", "TargetContent"):
        if isinstance(tool_input.get(k), str):
            old_parts.append(tool_input[k])
    for k in ("content", "new_string", "ReplacementContent", "CodeContent"):
        if isinstance(tool_input.get(k), str):
            new_parts.append(tool_input[k])
    edits = tool_input.get("edits") or tool_input.get("ReplacementChunks")
    if isinstance(edits, list):
        for item in edits:
            if isinstance(item, dict):
                for ok in ("old_string", "TargetContent"):
                    if isinstance(item.get(ok), str):
                        old_parts.append(item[ok])
                for nk in ("new_string", "ReplacementContent"):
                    if isinstance(item.get(nk), str):
                        new_parts.append(item[nk])
    return "\n".join(old_parts), "\n".join(new_parts)


def check_pre_tool_firewall(event: HookEvent, config: HookBrakeConfig) -> FirewallResult:
    """Inspect a PreToolUse event against safety, exfiltration, and test-integrity rules."""
    tool = event.tool_name.strip().lower()

    if tool in _SHELL_TOOLS:
        raw_cmd = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
        cmd = _normalize_shell_cmd(raw_cmd)
        if config.block_destructive_commands:
            for rule_id, pat, msg in _CATASTROPHIC_SHELL_RULES:
                if pat.search(cmd):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg}", rule_id)
            if _check_force_push_primary(cmd):
                return FirewallResult(
                    False,
                    "deny",
                    "[hookbrake:force-push-primary] Force-push against primary branch (main/master).",
                    "force-push-primary",
                )
        if config.block_exfiltration and _GIT_RECORD_PATTERN.search(cmd) and redact_secrets(cmd).count:
            return FirewallResult(
                False,
                "deny",
                "[hookbrake:secret-in-commit] A git commit or tag command contains text that looks like a credential. "
                "Remove it from the message first.",
                "secret-in-commit",
            )
        if config.block_exfiltration:
            for rule_id, pat, msg in _EXFIL_SHELL_RULES:
                if pat.search(cmd):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg}", rule_id)
        for idx, raw_pat in enumerate(config.custom_block_patterns):
            try:
                if re.search(raw_pat, cmd):
                    return FirewallResult(
                        False,
                        "deny",
                        f"[hookbrake:custom-{idx}] Command matched custom block pattern '{raw_pat}'.",
                        f"custom-{idx}",
                    )
            except re.error as exc:
                sys.stderr.write(f"[hookbrake] Warning: ignoring invalid custom regex '{raw_pat}': {exc}\n")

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
                old_txt, written = _extract_old_and_new_text(event.tool_input)
                action = "deny" if config.strict_tests else "warn"
                allowed = action != "deny"
                for rule_id, pat, msg in _TEST_TAMPER_RULES:
                    if pat.search(written):
                        return FirewallResult(allowed, action, f"[hookbrake:{rule_id}] {msg}", rule_id)
                if old_txt:
                    old_asserts = len(_ASSERTION_PATTERN.findall(old_txt))
                    new_asserts = len(_ASSERTION_PATTERN.findall(written))
                    if old_asserts > 0 and new_asserts < old_asserts:
                        return FirewallResult(
                            allowed,
                            action,
                            f"[hookbrake:assertion-removed] Edit reduces assertions in test file ({old_asserts} -> {new_asserts}).",
                            "assertion-removed",
                        )

    return FirewallResult(True, "allow")
