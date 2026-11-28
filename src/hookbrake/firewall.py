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
_SENSITIVE_TARGET = rf"(?:(?<!process)(?<!import\.meta)\.env(?:\.(?!example{_PATH_END}|sample{_PATH_END}|template{_PATH_END})[A-Za-z0-9_.-]+)?{_PATH_END}|\.ssh[\\/]id_(?:rsa|ed25519|ecdsa){_PATH_END}|\.aws[\\/]credentials{_PATH_END}|\.pypirc{_PATH_END}|\.netrc{_PATH_END}|\.npmrc{_PATH_END}|\.kube[\\/]config{_PATH_END})"

_CATASTROPHIC_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "recursive-permission-wipe",
        re.compile(r"\bch(?:mod|own)\s+(?:-[a-zA-Z]+\s+)*-[a-zA-Z]*R[a-zA-Z]*\s+(?:-[a-zA-Z]+\s+)*\S+\s+(?:--\s+)?(?:/|~|\$HOME|/usr|/etc|/bin|/var|/home|/opt)/?(?=$|[\s;|&)>`<])", re.IGNORECASE),
        "Recursive chmod or chown on root, home or a top-level system directory.",
    ),
    (
        "destructive-rm-system",
        re.compile(
            r"\brm\s+(?:(?:--(?:recursive|force|no-preserve-root)|--(?=\s)|-(?=[a-zA-Z]*[rfRF])[a-zA-Z]+)\s+)+"
            r"(?:[\"']/(?:bin|boot|dev|etc|lib|lib64|opt|proc|root|sbin|sys|usr|var|home|Users|System|Library|Applications)(?:/\*?)?(?:[\"\'](?=$|[\s;|&)>`<])|(?=$|\s))|/(?:bin|boot|dev|etc|lib|lib64|opt|proc|root|sbin|sys|usr|var|home|Users|System|Library|Applications)(?:/\*?)?[\"\']?(?=$|[\s;|&)>`<]))"
        ),
        "Recursive force-delete of a top-level system or home-parent directory.",
    ),
    (
        "destructive-rm",
        re.compile(
            r"\brm\s+(?:(?:--(?:recursive|force|no-preserve-root)|--(?=\s)|-(?=[a-zA-Z]*[rfRF])[a-zA-Z]+)\s+)+"
            r"(?:[\"'](?:/|~|\$HOME|\$\{HOME\}|\$USERPROFILE|\$env:USERPROFILE|\*|\.\.)(?=$|[\s/\"\']|\*(?=[\"\']?(?:$|[\s/]))|\.\*(?=[\"\']?(?:$|\s)))|(?:/|~|\$HOME|\$\{HOME\}|\$USERPROFILE|\$env:USERPROFILE|\*|\.\.)(?=$|[\s/\"';|&)>`<]|\*(?=[\"\']?(?:$|[\s/;|&)>`<]))|\.\*(?=[\"\']?(?:$|[\s;|&)>`<]))))"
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
        "Direct shell read/encoding of sensitive credential file (.env, SSH private key, AWS/PyPI/npm/netrc credentials, kube config).",
    ),
    (
        "secret-file-copy",
        re.compile(rf"\b(?:cp|mv|install|ln|rsync|scp|gzip|bzip2|xz)\b(?:\s+-\S+)*\s+[^\s;|&<>]*{_SENSITIVE_TARGET}", re.IGNORECASE),
        "Copying or archiving a sensitive credential file (.env, SSH key, AWS/PyPI/npm/netrc credentials, kube config).",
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
    r"(?:^|[\\/])(?:\.env(?:\.(?!example$|sample$|template$)[A-Za-z0-9_.-]+)?|\.pypirc|\.netrc|\.npmrc|\.kube[\\/]config|\.aws[\\/]credentials|\.ssh[\\/]id_(?:rsa|ed25519|ecdsa))$",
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


# Pieces are disjoint (no input can match two ways), so matching stays linear even on hostile input.
_GIT_ARG = r"(?:\"[^\"]*\"|'[^']*'|[^\s\"']\S*)"
_GIT_VALUE_OPTS = r"(?:-[Cc]|--git-dir|--work-tree|--namespace|--exec-path|--super-prefix|--config-env)"
_GIT_PREFIX = r"\bgit\s+(?:" + _GIT_VALUE_OPTS + r"\s+" + _GIT_ARG + r"\s+|(?!" + _GIT_VALUE_OPTS + r"\s)-\S*\s+)*"
_GIT_RECORD_PATTERN = re.compile(_GIT_PREFIX + r"(?:commit|tag)\b")

# Several rules scan to the end of the line, which is quadratic on long inputs. Instead of silently skipping
# the checks on huge commands, deny them with an explicit reason.
MAX_CHECKED_COMMAND_CHARS = 5000

_NODE_MODULES_NPMRC = re.compile(r"(?:[^\s;|&<>]*/)?node_modules/(?:(?!\.\.(?:/|\s|$))[^\s/;|&<>]+/)*\.npmrc(?![\w.-])")
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")


def _is_search_only(cmd: str) -> bool:
    """True for a plain grep/rg search whose quoted text merely mentions a keyword (no chaining, redirects or substitution)."""
    bare = _QUOTED.sub("''", cmd)
    return bool(re.match(r"\s*(?:grep|egrep|fgrep|rg|ag|ack)\b[^;&|`<>]*$", bare)) and "$(" not in bare


# Contentious rules, enabled only by strict_policy: routine for some users, so never on by default.
_STRICT_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    ("strict-git-discard", re.compile(
        _GIT_PREFIX + r"(?:reset\s+--hard"
        r"|clean\s+(?![^;|&)\n]*?(?<!\S)-(?:[a-zA-Z]*n[a-zA-Z]*|-dry-run)\b)(?:-\S+\s+)*?-[a-zA-Z]*[fd]"
        r"|checkout\s+--\s+\."
        r"|restore\s+(?:(?!--staged\b|-S\b)-\S+\s+)*\.(?=$|[\s;|&)>`<])"
        r"|restore\s+(?:-\S+\s+)*(?:--worktree|-W)\s+(?:-\S+\s+)*\.(?=$|[\s;|&)>`<]))"), "Discards uncommitted work (strict policy)."),
    ("strict-infra-destroy", re.compile(r"\b(?:terraform|tofu)\s+destroy\b|\bkubectl\s+delete\s+(?:namespace|ns)\b|\bpulumi\s+destroy\b", re.IGNORECASE), "Infrastructure destroy command (strict policy)."),
    ("strict-cloud-destroy", re.compile(r"\baws\s+s3\s+rm\b[^\n]*--recursive|\baws\s+s3\s+rb\b[^\n]*--force|\baws\s+s3\s+rm\b[^\n]*\s-r\b|\bgsutil\s+(?:-m\s+)?rm\s+-r|\bgcloud\s+\S+\s+\S*\s*delete\b[^\n]*--quiet|\baz\s+group\s+delete\b", re.IGNORECASE), "Bulk cloud deletion command (strict policy)."),
    ("strict-docker-prune", re.compile(r"\bdocker\s+(?:system|volume)\s+prune\b|\bdocker\s+(?:image|container|builder)\s+prune\b[^\n]*(?:-a\b|--all)", re.IGNORECASE), "Docker prune removes images, containers or volumes (strict policy)."),
    ("strict-sql-drop", re.compile(r"\bDROP\s+(?:DATABASE|SCHEMA|TABLE)\b", re.IGNORECASE), "SQL DROP statement (strict policy)."),
    ("strict-env-dump", re.compile(r"(?:^|[;&|(]\s*|\bsudo\s+|\bcommand\s+|\bexec\s+)(?:/(?:usr/)?(?:local/)?bin/)?(?:printenv|env|export\s+-p|declare\s+-[xp]|compgen\s+-e|set)\s*(?:$|[;&)>]|\|(?!\s*(?:grep|egrep|fgrep|rg)\s+(?:-[A-Za-uw-z]+\s+)*['\"]?\w))"), "Environment dump would print every variable (strict policy)."),
    ("strict-env-dump", re.compile(r"/proc/(?:self|\d+|thread-self)/environ\b"), "Reading the process environment would print every variable (strict policy)."),
    ("strict-env-dump", re.compile(r"\b(?:python\d*|node|ruby|perl|php)\b[^\n]*?(?:os\.environ(?!\s*\[|\.get\b|\.setdefault\b)|process\.env(?!\.\w|\s*\[)|\bENV\.(?:to_h|to_a|each|inspect)|%ENV\b|\bgetenv\(\s*\))"), "Dumping the whole environment from a script (strict policy)."),
]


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
        # A package's own .npmrc under node_modules is not the user's credential file (a ".." segment keeps the check).
        cmd = _NODE_MODULES_NPMRC.sub("NODE_MODULES_PKG_NPMRC", cmd)
        if len(cmd) > MAX_CHECKED_COMMAND_CHARS and (config.block_destructive_commands or config.block_exfiltration):
            return FirewallResult(
                False,
                "deny",
                f"[hookbrake:command-too-long] Command is {len(cmd)} characters; HookBrake only checks commands up to "
                f"{MAX_CHECKED_COMMAND_CHARS}. Split it, or write large files with the editor tool.",
                "command-too-long",
            )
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
        if config.strict_policy:
            for rule_id, pat, msg in _STRICT_SHELL_RULES:
                if rule_id == "strict-sql-drop" and _is_search_only(cmd):
                    continue
                if pat.search(cmd):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg} Set strict_policy = false to allow.", rule_id)
        if config.block_exfiltration and _GIT_RECORD_PATTERN.search(cmd) and redact_secrets(cmd, strict=config.strict_policy).count:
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
