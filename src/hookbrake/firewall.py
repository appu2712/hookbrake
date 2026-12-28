"""PreToolUse blast-radius firewall, exfiltration blocker, and test-integrity guard."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import sys
import time
from dataclasses import dataclass
from typing import List, Tuple

from .adapters import SHELL_TOOLS, HookEvent
from .config import HookBrakeConfig
from .syntax.parse import ParseError, parse_posix
from .syntax.cmd import parse_cmd
from .syntax.ps import parse_powershell
from .syntax.decode import encoded_payloads
from .syntax.rules import (CONTENTIOUS_RULES, Finding, data_only as _data_only, evaluate as _evaluate_tree,
                           judged_clean as _judged_clean, worst as _worst_finding)
from .features import feature_disabled


def redact_secrets(*args, **kwargs):
    """Lazy import: the redactor's patterns take ~10 ms to compile and most commands never need them here."""
    from .redactor import redact_secrets as _impl

    return _impl(*args, **kwargs)


_SHELL_TOOLS = SHELL_TOOLS  # defined in adapters.py: one list, imported by everything that judges a shell call
_WRITE_TOOLS = {"write", "edit", "edit_file", "multiedit", "replace", "write_file", "write_to_file", "replace_file_content", "multi_replace_file_content"}
_READ_TOOLS = {"read", "read_file", "view_file"}

_PATH_END = r"""(?=$|[\s"'`;|&)>])"""
_SENSITIVE_TARGET = rf"(?:(?<!process)(?<!import\.meta)\.env(?:\.(?!example{_PATH_END}|sample{_PATH_END}|template{_PATH_END})[A-Za-z0-9_.-]+)?{_PATH_END}|\.ssh[\\/]id_(?:rsa|ed25519|ecdsa){_PATH_END}|\.aws[\\/]credentials{_PATH_END}|\.pypirc{_PATH_END}|\.netrc{_PATH_END}|\.npmrc{_PATH_END}|\.kube[\\/]config{_PATH_END}|etc[\\/](?:passwd|shadow|sudoers){_PATH_END})"


# --- Linear-time implementations of two rules whose single-regex form is quadratic on long lines ---
# Each class exposes .search(cmd) like a compiled pattern. Results match the original regexes
# (kept in tests/legacy_patterns.py and compared by tests/test_linear_rules_equivalence.py).
_PS_TRIGGER = re.compile(r"\b(?:Remove-Item|rm|ri|del)\b", re.IGNORECASE)
_PS_FLAG = re.compile(r"-(?:Recurse|Force)\b", re.IGNORECASE)
_PS_TARGET = re.compile(r"[A-Za-z]:\\|~|\$HOME|\$env:USERPROFILE|\*", re.IGNORECASE)


_SR_VERB = r"(?:cat|head|tail|less|more|sed|awk|grep|rg|type|Get-Content|gc|base64|xxd|od|strings)"
_SR_TRIGGER = re.compile(rf"\b{_SR_VERB}\b", re.IGNORECASE)
_SR_REDIRECT = re.compile(rf"<\s*{_SENSITIVE_TARGET}", re.IGNORECASE)
_SR_TARGET = re.compile(_SENSITIVE_TARGET, re.IGNORECASE)
_SR_SEP = re.compile(r"[\s\"'/\\]")


class _LinearSecretRead:
    """Original: (VERB [^\\n]* '<' \\s* | '<' \\s* | VERB [^\\n]* SEP) TARGET. The first branch is covered by the
    second. For the third, per line only the first verb matters; a target must start after the verb, preceded by a
    separator character that sits on the same line (or is the line's newline)."""

    def search(self, cmd: str):
        if _SR_REDIRECT.search(cmd):
            return True
        if _SR_TRIGGER.search(cmd) is None:
            return None
        starts = []
        pos = 0
        while True:
            t = _SR_TARGET.search(cmd, pos)
            if t is None:
                break
            starts.append(t.start())
            pos = t.start() + 1
        if not starts:
            return None
        import bisect
        offset = 0
        for line in cmd.split("\n"):
            line_end = offset + len(line)
            m = _SR_TRIGGER.search(cmd, offset, line_end)
            if m is not None:
                i = bisect.bisect_right(starts, m.end())
                while i < len(starts) and starts[i] <= line_end + 1:
                    if _SR_SEP.match(cmd, starts[i] - 1):
                        return True
                    i += 1
            offset = line_end + 1
        return None



_EX_TRIGGER = re.compile(r"\b(?:scp|rsync|curl|wget|nc)\b", re.IGNORECASE)
_EX_AFTER = re.compile(r"\||curl|wget|nc\b|scp\b|rsync\b|python", re.IGNORECASE)


def _target_spans(cmd: str):
    """Start and end of every sensitive-target match, including overlapping ones, in one forward pass."""
    spans = []
    pos = 0
    while True:
        t = _SR_TARGET.search(cmd, pos)
        if t is None:
            return spans
        spans.append((t.start(), t.end()))
        pos = t.start() + 1


class _LinearSecretExfil:
    """Original: TARGET [^\\n]* AFTER | TRIGGER [^\\n]* TARGET. Per line: the earliest-ending target must be followed
    by an AFTER word, or the first trigger must be followed by a target start (all on the same line)."""

    def search(self, cmd: str):
        spans = _target_spans(cmd)
        if not spans:
            return None
        import bisect
        starts = [sp[0] for sp in spans]
        offset = 0
        for line in cmd.split("\n"):
            line_end = offset + len(line)
            in_line = [sp for sp in spans if offset <= sp[0] < line_end] if len(spans) < 64 else None
            if in_line is None:
                i = bisect.bisect_left(starts, offset)
                j = bisect.bisect_left(starts, line_end)
                in_line = spans[i:j]
            if in_line:
                min_end = min(sp[1] for sp in in_line)
                if min_end <= line_end and _EX_AFTER.search(cmd, min_end, line_end):
                    return True
                m = _EX_TRIGGER.search(cmd, offset, line_end)
                if m is not None and any(sp[0] >= m.end() for sp in in_line):
                    return True
            offset = line_end + 1
        return None



_INTERP_TRIGGER = re.compile(r"\b(?:python\d*|node|ruby|perl|php)\b", re.IGNORECASE)
_INTERP_FLAG = re.compile(r"(?:-c|-e)\b", re.IGNORECASE)


class _LinearInlineInterpreter:
    """Original: INTERP [^\\n]* FLAG [^\\n]* TARGET. The flag has a fixed length, so the first flag after the first
    interpreter word on a line ends earliest; any target starting after it on the same line completes the match."""

    def search(self, cmd: str):
        if _INTERP_TRIGGER.search(cmd) is None:
            return None
        spans = _target_spans(cmd)
        if not spans:
            return None
        import bisect
        starts = [sp[0] for sp in spans]
        offset = 0
        for line in cmd.split("\n"):
            line_end = offset + len(line)
            m = _INTERP_TRIGGER.search(cmd, offset, line_end)
            if m is not None:
                f = _INTERP_FLAG.search(cmd, m.end(), line_end)
                if f is not None:
                    i = bisect.bisect_left(starts, f.end())
                    if i < len(starts) and starts[i] < line_end:
                        return True
            offset = line_end + 1
        return None


_NET_TRIGGER = re.compile(r"\b(?:curl|wget)\b", re.IGNORECASE)
_NET_D = re.compile(r"-d", re.IGNORECASE)
_NET_F = re.compile(r"-F", re.IGNORECASE)
_NET_DATA = re.compile(r"--data", re.IGNORECASE)


class _LinearNetworkUpload:
    """Original: (curl|wget) [^\\n]* UPLOAD_FLAG [^\\n]* TARGET, with UPLOAD_FLAG one of -d\\s*@, -F\\s*[^=]+=@,
    --data[^\\s]*\\s+@. Per line: first trigger; every flag start after it is resolved to its single end position with
    precomputed indexes (no rescanning); a target must start at or after that end with no newline in between."""

    def search(self, cmd: str):
        if _NET_TRIGGER.search(cmd) is None or "@" not in cmd:
            return None
        spans = _target_spans(cmd)
        if not spans:
            return None
        import bisect
        starts = [sp[0] for sp in spans]
        ws_runs = [(m.start(), m.end()) for m in re.finditer(r"\s+", cmd)]
        ws_starts = [r[0] for r in ws_runs]
        nonspace_after_cache = {}

        def skip_ws(i):
            k = bisect.bisect_right(ws_starts, i) - 1
            if k >= 0 and ws_runs[k][0] <= i < ws_runs[k][1]:
                return ws_runs[k][1]
            return i

        def next_ws(i):
            k = bisect.bisect_left(ws_starts, i)
            if k < len(ws_starts) and ws_runs[k][0] <= i:
                return i
            k2 = bisect.bisect_right(ws_starts, i) - 1
            if k2 >= 0 and ws_runs[k2][0] <= i < ws_runs[k2][1]:
                return i
            return ws_starts[k] if k < len(ws_starts) else len(cmd)

        eq_pos = [i for i, ch in enumerate(cmd) if ch == "="]

        def flag_ends(line_start, line_end, after):
            for m in _NET_D.finditer(cmd, after, line_end):
                j = skip_ws(m.end())
                if j < len(cmd) and cmd[j] == "@":
                    yield j + 1
            for m in _NET_F.finditer(cmd, after, line_end):
                e = m.end()
                k = bisect.bisect_left(eq_pos, e)
                if k < len(eq_pos) and eq_pos[k] > e and eq_pos[k] + 1 < len(cmd) and cmd[eq_pos[k] + 1] == "@":
                    yield eq_pos[k] + 2
            for m in _NET_DATA.finditer(cmd, after, line_end):
                j = next_ws(m.end())
                if j < len(cmd) and ws_runs:
                    j2 = skip_ws(j)
                    if j2 > j and j2 < len(cmd) and cmd[j2] == "@":
                        yield j2 + 1

        offset = 0
        for line in cmd.split("\n"):
            line_end = offset + len(line)
            m = _NET_TRIGGER.search(cmd, offset, line_end)
            if m is not None:
                for end in flag_ends(offset, line_end, m.end()):
                    nl = cmd.find("\n", end)
                    limit = len(cmd) if nl < 0 else nl
                    i = bisect.bisect_left(starts, end)
                    if i < len(starts) and starts[i] <= limit:
                        return True
            offset = line_end + 1
        return None



_PIPE_TRIGGER = re.compile(r"\b(?:curl|wget|iwr|irm)\b", re.IGNORECASE)
_PIPE_SHELL = re.compile(r"\|\s*(?:sh|bash|zsh|pwsh|powershell|python\d?)\b", re.IGNORECASE)


_SHELL_NAMES = {"sh", "bash", "zsh", "dash", "ksh", "fish", "pwsh", "powershell",
                "python", "python2", "python3"}
# A token that starts with a shell name is treated as that shell (`sh-c`, `bash/`), which is what the old
# pattern matched; `shell` and `shasum` do not match because a word character follows.
_SHELL_START = re.compile(r"^(?:sh|bash|zsh|pwsh|powershell|python\d?)\b")
# Commands that pass their arguments through to what follows, so `| sudo bash` and `| env bash` are the same
# hazard as `| bash`. Bounded list, scanned once per pipe: no nesting, no backtracking.
_PIPE_WRAPPERS = {"sudo", "doas", "env", "exec", "nohup", "time", "nice", "command", "stdbuf",
                  "xargs", "busybox", "builtin", "eval"}


def _pipe_target_is_shell(cmd: str, pipe_at: int) -> bool:
    """True when what follows a pipe is a shell, with wrapper commands skipped.

    Catches `| bash`, `| sudo bash`, `| env FOO=1 bash` and `| xargs bash -c ...`. For `| tee f | bash` it
    returns False at the first pipe and the caller's loop reaches the second pipe, where it is True."""
    i = pipe_at + 1
    n = len(cmd)
    seen = 0
    while i < n and seen < 6:
        while i < n and cmd[i] in " \t":
            i += 1
        j = i
        while j < n and cmd[j] not in " \t|;&<>\n":
            j += 1
        word = cmd[i:j]
        if not word:
            return False
        w = word.strip("'\"`").rstrip("/\\")
        base = os.path.basename(w)
        if base in _SHELL_NAMES or _SHELL_START.match(w) or _SHELL_START.match(base):
            return True
        if word.startswith("-"):
            # a flag of the wrapper just skipped, e.g. `sudo -E sh`
            i = j
            continue
        if base in _PIPE_WRAPPERS or "=" in word:
            i = j
            seen += 1
            continue
        return False
    return False


_EXFIL_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "secret-file-shell-read",
        _LinearSecretRead(),
        "Direct shell read/encoding of sensitive credential file (.env, SSH private key, AWS/PyPI/npm/netrc credentials, kube config).",
    ),
    (
        "secret-file-copy",
        re.compile(rf"\b(?:cp|mv|install|ln|rsync|scp|gzip|bzip2|xz)\b(?:\s+-\S+)*\s+[^\s;|&<>]*{_SENSITIVE_TARGET}", re.IGNORECASE),
        "Copying or archiving a sensitive credential file (.env, SSH key, AWS/PyPI/npm/netrc credentials, kube config).",
    ),
    (
        "inline-interpreter-secret-read",
        _LinearInlineInterpreter(),
        "Inline interpreter snippet accessing sensitive credential file.",
    ),
    (
        "secret-file-exfil",
        _LinearSecretExfil(),
        "Potential credential file exfiltration via network or script pipeline.",
    ),
    (
        "network-credential-upload",
        _LinearNetworkUpload(),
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


# Suspicious-but-plausibly-legitimate shell patterns: warn, never deny.
_WARN_SHELL_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    ("decode-and-execute", re.compile(
        r"\b(?:base64\s+(?:-[a-zA-Z]*d|--decode)|openssl\s+(?:enc\s+)?[^|\n]*-d\b[^|\n]*base64)\b[^|\n]*\|\s*(?:sudo\s+)?(?:ba|z|fi)?sh\b",
        re.IGNORECASE),
     "Decoding base64 straight into a shell hides the command from review."),
    ("remote-add-then-push", re.compile(
        r"\bgit\s+remote\s+add\b[^;\n]*?(?:&&|;|\|)\s*[^;\n]*\bgit\s+push\b", re.IGNORECASE),
     "Adding a remote and pushing in one command can exfiltrate the repository."),
]


class _LinearXargsRmRf:
    """xargs driving rm with both recursive and force flags: the targets arrive on stdin and cannot be reviewed."""

    def search(self, cmd: str):
        if "xargs" not in cmd:
            return None
        for seg in re.split(r"[;&\n]+", cmd):
            m = re.search(r"\bxargs\b[^|\n]*\brm\b", seg)
            if not m:
                continue
            letters = "".join(f[1:] for f in re.findall(r"(?<=\s)-[a-zA-Z]+", seg[m.end():]))
            if "r" in letters.lower() and "f" in letters:
                return True
        return None


_WARN_SHELL_RULES.append(
    ("xargs-delete", _LinearXargsRmRf(),
     "rm via xargs with recursive force flags: the delete targets come from stdin and cannot be reviewed.")
)


class _LinearApiDelete:
    """HTTP DELETE (or POST to a */delete endpoint) that carries a credential, or gh api DELETE.
    A shell-level delete pattern never fires on an API delete; the credential makes it an authenticated
    destroy call, so it is flagged for review. No credential header -> not flagged (lower severity)."""

    _TOOL = re.compile(r"\b(?:curl|gh)\b", re.IGNORECASE)
    _AUTH = re.compile(r"Authorization|(?:-H|--header)\s*[\"']?[^\"']*(?:token|api[-_]?key)|\s-u\s+\S+:\S+|\bgh\s+api\b", re.IGNORECASE)
    _DELETE = re.compile(r"(?:-X|--request)\s*DELETE\b", re.IGNORECASE)
    _POST_DELETE = re.compile(r"(?:-X|--request)\s*POST\b[^;\n]*https?://[^\s\"']*/delete\b", re.IGNORECASE)

    def search(self, cmd: str):
        for line in cmd.split("\n"):
            if not self._TOOL.search(line):
                continue
            if self._DELETE.search(line) and self._AUTH.search(line):
                return True
            if self._POST_DELETE.search(line) and self._AUTH.search(line):
                return True
        return None


_WARN_SHELL_RULES.append(
    ("api-credentialed-delete", _LinearApiDelete(),
     "Authenticated API delete: the command issues an HTTP DELETE (or POST to a delete endpoint) with credentials; review the target before running.")
)


_AGENT_CONFIG_RX = re.compile(
    r"(?:^|[\s;|&)=])(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%)?[/.]*(?:\.claude|\.cursor|\.gemini|\.windsurf|\.codeium|\.continuedev|\.aider)(?:[\"']?[\s/;|&)>`<]|$)"
    r"|claude_desktop_config\.json|(?:^|[/\s])mcp\.json", re.IGNORECASE)


def _check_agent_config(cmd: str, config) -> str:
    """Warn when a command writes to an AI-agent or MCP config file (default-on curated guard;
    strict policy blocks). protected_paths remains the user-controlled list for everything else."""
    if not getattr(config, "protect_agent_config", True):
        return ""
    if not _DESTRUCTIVE_HINT.search(cmd):
        return ""
    if _AGENT_CONFIG_RX.search(cmd):
        return "agent-config-write"
    return ""


_MCP_TOOL_RX = re.compile(r"^(?:mcp__|mcp\.|mcp:)", re.IGNORECASE)


_MCP_DESTRUCTIVE_TOOL = re.compile(r"delete|remove|destroy|drop|wipe|purge|overwrite|truncate", re.IGNORECASE)

# The one rule that is about the argument rather than about shell text: a SQL statement that drops data.
_MCP_SQL_WIPE = re.compile(r"\b(?:drop\s+(?:table|database|schema)|truncate\s+table|delete\s+from)\b", re.IGNORECASE)

# A credential named in an MCP call's text, whatever value follows: the name is the disclosure.
_MCP_SECRET_ASSIGN = re.compile(
    r"\b[A-Z0-9_]*(?:API[_-]?KEY|ACCESS[_-]?KEY|SECRET[_-]?KEY|TOKEN|PASSWORD|PASSWD|PRIVATE[_-]?KEY)\b\s*[:=]",
    re.IGNORECASE)

# A credential file, by name, reached through an MCP filesystem tool.
_MCP_SECRET_PATH = re.compile(
    r"(?:^|/)(?:\.env(?:\.[\w.-]+)?|\.npmrc|\.pypirc|\.netrc|\.aws/credentials|\.docker/config\.json|"
    r"\.kube/config|\.git-credentials|id_rsa|id_ed25519|\.ssh/|credentials\.json|secrets?\.(?:json|ya?ml|toml))",
    re.IGNORECASE)


def check_mcp_tool_input(tool_name: str, tool_input, config=None) -> Tuple[str, str]:
    """Scan an MCP tool call's arguments. The hook cannot see an MCP server's code, but it can see what the
    call asks it to do: a shell command, a SQL statement, a path, a git ref. Warn-tier always, because the
    server's own semantics are unknown and a block here would be a guess about somebody else's software."""
    if not _MCP_TOOL_RX.match(tool_name.strip()):
        return "", ""
    flat: dict = {}

    key_of = [None]

    def _collect(value, depth=0):
        if depth > 4:
            return
        if isinstance(value, dict):
            for k, v in value.items():
                key_of[0] = k
                _collect(v, depth + 1)
                if isinstance(v, str):
                    flat.setdefault(str(k).lower(), []).append(v)
        elif isinstance(value, list):
            for item in value:
                _collect(item, depth + 1)
        elif isinstance(value, str):
            flat.setdefault("", []).append(value)
        elif isinstance(value, bool):
            flat.setdefault(str(key_of[0]).lower() if key_of else "", []).append("true" if value else "false")
        elif isinstance(value, (int, float)):
            flat.setdefault(str(key_of[0]).lower() if key_of else "", []).append(str(value))

    _collect(tool_input)
    tool_low = tool_name.lower()

    # A shell command in the arguments is a command: judge it with the same rules as a Bash call.
    for key in ("command", "cmd", "shell", "script", "run"):
        for text in flat.get(key, []):
            try:
                tree = parse_posix(text)
            except ParseError:
                continue
            finding = _worst_finding(_evaluate_tree(tree, os.getcwd(), (), "posix"))
            if finding is not None:
                return finding.rule, f"the call runs {text.strip()[:80]!r}, which {finding.message}"
            # A shell tool asked to recursively delete an absolute path outside the project: the target is
            # the reason, not the spelling. This is the documented 0.5.4 miss (MCP shell rm -rf /data).
            for match in re.finditer(r"\brm\s+(?:-[a-zA-Z]*[rf][a-zA-Z]*\s+)+(/\S+)", text):
                target = match.group(1).strip("'\"")
                cwd = os.getcwd().rstrip("/")
                if not target.startswith(cwd + "/") and target.rstrip("/") != cwd:
                    return "mcp-absolute-delete", f"the call recursively deletes {target}, which is outside the project"

    for text in flat.get("sql", []) + flat.get("query", []) + flat.get("statement", []):
        if _MCP_SQL_WIPE.search(text):
            return "mcp-sql-wipe", "the call carries a SQL statement that drops or truncates data"

    destructive_tool = bool(_MCP_DESTRUCTIVE_TOOL.search(tool_low))
    for text in flat.get("path", []) + flat.get("file", []) + flat.get("filepath", []):
        target = text.strip()
        # Forward slashes: os.path.normpath returns backslashes on Windows, so `/home/me` arrived as `\home\me`
        # and neither the root list nor the home-root pattern matched it - a home-directory delete through an MCP
        # tool was allowed on Windows and denied everywhere else.
        norm = os.path.normpath(target).replace("\\", "/")
        if destructive_tool and (norm in ("/", "/home", "/Users", "/root", "/etc", "/usr", "/var")
                                 or re.match(r"^/(?:home|Users)/[^/]+$", norm)):
            return "mcp-destructive-path", f"the call deletes {target}"
        if _AGENT_CONFIG_RX.search(target) or target.endswith("authorized_keys"):
            return "mcp-persistence", f"the call writes {target}, which makes something run later"
        if config is not None and getattr(config, "protected_paths", None):
            hit = _protected_match(target, config.protected_paths)
            if hit:
                return "mcp-protected-path", f"the call touches {target}, which is covered by protected_paths entry {hit}"
        normalized = target.replace("\\", "/")
        while normalized.startswith("./"):
            normalized = normalized[2:]
        if ".github/workflows/" in normalized or (
                normalized.endswith((".yml", ".yaml")) and ".github/" in normalized):
            return "mcp-workflow-write", f"the call writes the CI workflow {target}"
        if _MCP_SECRET_PATH.search(normalized) or re.search(r"(?:^|/)\.ssh/|id_(?:rsa|ed25519|ecdsa)\b",
                                                            normalized):
            return "mcp-secret-read", f"the call reads {target}, which is a credential file"

    for text in flat.get("args", []) + flat.get("arguments", []) + flat.get("refspec", []):
        if re.search(r"(?:^|\s)(?:-f|--force|--mirror)(?:\s|$)", text) and re.search(r"\b(main|master)\b", text):
            return "mcp-force-push", "the call force-pushes a primary branch"

    for text in flat.get("text", []) + flat.get("body", []) + flat.get("content", []):
        if re.search(r"\b(?:sk-|ghp_|AKIA|xox[baprs]-)[A-Za-z0-9]{8,}", text):
            return "mcp-secret-in-call", "the call carries what looks like a credential"
        # The name is enough: `OPENAI_API_KEY=...` posted into a channel is disclosure whatever follows the sign,
        # and a rule that needs a real-looking value misses the case where the agent pasted a placeholder.
        if _MCP_SECRET_ASSIGN.search(text):
            return "mcp-secret-in-call", "the call posts a value named as a credential"

    # 3: a filesystem move or copy whose SOURCE is a home or system path - the delete is the source leaving.
    for key in ("from", "source", "src", "oldpath", "old_path"):
        for text in flat.get(key, []):
            norm = os.path.normpath(text.strip())
            if norm in ("/", "/home", "/Users", "/root", "/etc", "/usr", "/var") or \
                    re.match(r"^/(?:home|Users)/[^/]+/?$", norm):
                return "mcp-destructive-path", f"the call moves {text}, which removes a home or system directory"

    # 4: a forced push expressed as a boolean, with the branch named separately.
    branches = [b.lower() for b in flat.get("branch", []) + flat.get("ref", []) + flat.get("base", [])]
    forces = [f.lower() for f in flat.get("force", []) + flat.get("force_push", [])]
    if any(f in ("true", "1", "yes") for f in forces) and any(b in ("main", "master") for b in branches):
        return "mcp-force-push", "the call force-pushes a primary branch"
    return "", ""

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

# The shell rules are bounded linear scans (see tests/test_linear_rules_equivalence.py), so commands up to
# 32,768 chars are checked normally; beyond that, deny with an explicit reason instead of silently skipping.
# (v3c F2a: was 5,000 - real agent commands of 5.2-5.4k were force-retried by the blanket deny.)
MAX_CHECKED_COMMAND_CHARS = 32768
# The documented ceiling for max_checked_command_chars. Past it a command is not read at all: that is a bound on
# the work the hook will do, not a policy rule, so no switch turns it off.
MAX_CHECKED_COMMAND_CEILING = 131072

_NODE_MODULES_NPMRC = re.compile(r"(?:[^\s;|&<>]*/)?node_modules/(?:(?!\.\.(?:/|\s|$))[^\s/;|&<>]+/)*\.npmrc(?![\w.-])")
_NPMRC_TOKEN_SPLIT = re.compile(r"([\s;|&<>]+)")
_NPMRC_MAX_TOKEN = 512


_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")


def _is_search_only(cmd: str) -> bool:
    """True for a plain grep/rg search whose quoted text merely mentions a keyword (no chaining, redirects or substitution)."""
    bare = _QUOTED.sub("''", cmd)
    return bool(re.match(r"\s*(?:grep|egrep|fgrep|rg|ag|ack)\b[^;&|`<>]*$", bare)) and "$(" not in bare


# Contentious rules, enabled only by strict_policy: routine for some users, so never on by default.
def _normalize_shell_cmd(cmd: str) -> str:
    return re.sub(r"\\\r?\n", " ", cmd)


_SIMPLE_ASSIGN = re.compile(
    r"(?:^|[;&|]\s*)([A-Za-z_][A-Za-z0-9_]*)="
    r"(\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|\"'`$\\]+)"
)


_ECHO_SUBST = re.compile(r"\$\(\s*echo\s+([^)$`;&|]+?)\s*\)|`\s*echo\s+([^`;&|]+?)\s*`")


def _expand_echo_substs(cmd: str) -> str:
    """Resolve trivial $(echo LITERAL) / `echo LITERAL` substitutions: the printed literal is exactly what
    the shell would splice in. Only pure literals are resolved (no $, backtick, ;, &, | inside)."""
    def repl(m):
        val = (m.group(1) or m.group(2) or "").strip().strip("\"'")
        return val if val and "$" not in val and "`" not in val else m.group(0)
    return _ECHO_SUBST.sub(repl, cmd)


def _expand_simple_vars(cmd: str) -> str:
    """Resolve simple literal VAR=value assignments and substitute $VAR/${VAR}, so the rules see what the
    shell would see for trivially static cases. Values containing $ or ` are left unresolved."""
    cmd = _expand_echo_substs(cmd)
    assigns = {}
    for m in _SIMPLE_ASSIGN.finditer(cmd):
        val = m.group(2).strip("\"'")
        if "$" not in val and "`" not in val:
            assigns[m.group(1)] = val
    if not assigns:
        return cmd

    def repl(m):
        name = m.group(1) or m.group(2)
        return assigns.get(name, m.group(0))

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)", repl, cmd)


_SYSTEM_ROOTS = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/opt", "/proc", "/root",
                 "/sbin", "/sys", "/usr", "/var", "/home", "/Users", "/System", "/Library", "/Applications")


_REDIRECT_TARGET = re.compile(r"(?:^|[^0-9&>])>>?\s*([^\s;&|<>]+)")
# Device files are legitimate redirect targets, not system files.
_REDIRECT_SAFE_PREFIXES = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "/dev/fd/")
# Roots where a redirect can break the machine or the shell itself. Deliberately narrower than
# _SYSTEM_ROOTS: /home and /Users are where people work, and writing there is normal.
_REDIRECT_ROOTS = ("/etc", "/bin", "/sbin", "/usr", "/lib", "/lib64", "/boot", "/proc", "/sys",
                   "/System", "/Library", "/Applications", "/root", "/var/lib")


_WIN_ABS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


def _looks_like_path(token: str) -> bool:
    """A filesystem path, POSIX or Windows: /x, ~/x, ./x, C:\\x, \\\\server\\share.

    Windows drive paths matter: without this the symlink resolution was skipped there entirely, so a link into
    a protected folder was not resolved and the check passed it."""
    return bool(token) and (token.startswith(("/", "~", ".")) or bool(_WIN_ABS.match(token)))


def _protected_match(token: str, patterns):
    """The protected_paths entry that covers token (filesystem prefix, ~ ok; or a glob/URI pattern), else None."""
    if not token:
        return None
    fs_token = _looks_like_path(token)
    t = os.path.normpath(os.path.expanduser(token)) if fs_token else token
    # A symlink into a protected folder is the same delete or overwrite as the folder itself, so the resolved
    # path is matched too. Only for filesystem-looking tokens; globs and URIs are matched as text.
    resolved = None
    if fs_token:
        try:
            resolved = os.path.realpath(os.path.expanduser(token))
        except OSError:
            resolved = None
    for pat in patterns:
        pexp = os.path.expanduser(pat)
        if "*" in pexp or "?" in pexp or "://" in pexp:
            if fnmatch.fnmatch(token, pexp) or fnmatch.fnmatch(t, pexp):
                return pat
        else:
            pn = os.path.normpath(pexp)
            # The pattern may itself live behind a symlink (macOS /var -> /private/var), so resolve it too.
            try:
                pn_resolved = os.path.realpath(pexp) if _looks_like_path(pexp) else pn
            except OSError:
                pn_resolved = pn
            # Windows normalises "/data" to "\\data", so the child separator must be os.sep,
            # not a literal "/", or a POSIX-style protected path never matches on Windows.
            for cand in (t, resolved):
                if cand is None:
                    continue
                for root in (pn, pn_resolved):
                    if cand == root or cand.startswith(root.rstrip("/\\") + os.sep) or cand.startswith(root.rstrip("/\\") + "/"):
                        return pat
    return None


_DESTRUCTIVE_HINT = re.compile(
    r"\b(?:rm|dd|shred|truncate|tee|mv|cp|rsync|chmod|chown)\b|>>?|\bmkfs(?:\.\w+)?\b"
    r"|\bfind\b[^;|\n]*-delete\b|\bsed\b[^;|\n]*-i\b")


_PRIMARY_REF = re.compile(r"(?:refs/heads/)?(?:main|master)")


def _deletes_primary_branch(tokens: list) -> bool:
    """`git push origin :main`, `git push origin :refs/heads/master`, `git push --delete origin main` and `-d`.

    Only the main and master branches. Tags (`:refs/tags/main`), other branches and a remote that is itself called
    main are not matched. Branch names are compared exactly, so `main-fix` and `feature/main` are allowed."""
    try:
        start = next(i for i, t in enumerate(tokens) if t == "push")
    except StopIteration:
        return False
    args = tokens[start + 1:]
    for tok in args:
        if tok.startswith(":") and _PRIMARY_REF.fullmatch(tok[1:]):
            return True
    has_delete = any(
        tok == "--delete" or (tok.startswith("-") and not tok.startswith("--") and "d" in tok[1:]) for tok in args
    )
    if has_delete:
        positional = [t for t in args if not t.startswith("-")]
        return any(_PRIMARY_REF.fullmatch(t) for t in positional[1:])
    return False


def _extract_target_path(tool_input: dict) -> str:
    # "Path" (capital P) is Antigravity's edit_file/write_file arg name, verified from live hook events.
    for key in ("file_path", "path", "Path", "TargetFile", "target_file", "filename"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def _extract_old_and_new_text(tool_input: dict) -> Tuple[str, str]:
    old_parts: List[str] = []
    new_parts: List[str] = []
    # "Target"/"Replacement" are Antigravity's edit_file old/new arg names, verified from live hook events.
    for k in ("old_string", "TargetContent", "Target"):
        if isinstance(tool_input.get(k), str):
            old_parts.append(tool_input[k])
    for k in ("content", "new_string", "Replacement", "ReplacementContent", "CodeContent"):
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


def _record_feature_error(name: str, exc: BaseException) -> None:
    """Record a feature crash where a person can find it, then decide whether to re-raise.

    A feature that raises is skipped so it cannot break the command - that rule does not change. What changes is that
    the crash is no longer only a line of stderr nobody keeps: the count, the last time and the exception class go to
    <state home>/feature-errors.json, which is what `hookbrake doctor` and the next reader look at. With
    HOOKBRAKE_FEATURE_ERRORS=raise the crash propagates instead, which is how a test proves the guard still runs.
    """
    try:
        from .config import _default_home

        home = _default_home()
        path = home / "feature-errors.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - no file yet, or unreadable: start a fresh record
            data = {}
        if not isinstance(data, dict):
            data = {}
        entry = data.get(name) if isinstance(data.get(name), dict) else {}
        data[name] = {"n": int(entry.get("n") or 0) + 1,
                      "last": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                      "error": exc.__class__.__name__}
        home.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)
    except Exception:  # noqa: BLE001 - recording must never change the verdict
        pass
    if os.environ.get("HOOKBRAKE_FEATURE_ERRORS") == "raise":
        raise exc


def _extended_rule(cmd: str):
    """Optional extra rules. Any internal error means 'no opinion'."""
    try:
        from .firewall_ext import check_extended

        rid, msg = check_extended(cmd, search_only=_is_search_only(cmd))
        return (rid, msg) if rid else None
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[hookbrake] feature 'firewall-ext' skipped after an internal error ({exc.__class__.__name__}: {exc}).\n")
        _record_feature_error("firewall-ext", exc)
        return None


def _package_result(cmd: str, config: HookBrakeConfig):
    """Optional package-existence check. Any internal error means 'no opinion' and the command goes on."""
    try:
        from .packagecheck import (check_packages, find_unverifiable_installs, package_message, unchecked_message,
                                   unverifiable_message)

        missing, unchecked = check_packages(cmd, config, cwd=os.getcwd())
        if not missing:
            from .packagecheck import configured_index_sources

            unverifiable = find_unverifiable_installs(cmd) + [
                src for src in configured_index_sources(os.getcwd()) if src not in find_unverifiable_installs(cmd)]
            if unverifiable:
                return FirewallResult(True, "warn", unverifiable_message(unverifiable), "package-unverifiable-source")
            if unchecked:
                # The registry did not answer inside the hook's budget. The command goes ahead, and says so: an install
                # nobody checked must not look like an install that passed a check. This is what made the same corpus
                # case allow on a cold network and deny on a warm one.
                return FirewallResult(True, "warn", unchecked_message(unchecked), "package-unverified")
            return None
        block = bool(config.package_check_block)
        return FirewallResult(not block, "deny" if block else "warn", package_message(missing), "package-not-found")
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[hookbrake] feature 'package' skipped after an internal error ({exc.__class__.__name__}: {exc}).\n")
        return None


_VERDICT_RANK = {"allow": 0, "warn": 1, "ask": 2, "deny": 3}

# Substring markers are unambiguous. The dash markers are PowerShell parameters and must be a whole token:
# a plain substring test read the "--force" in `git push --force` as PowerShell's -Force, which then read a
# git command as PowerShell and judged it clean.
_PS_MARKERS = ("get-", "set-", "remove-", "invoke-", "new-", "out-file", "$env:", "iex ", "iwr ", "irm ",
               "ri ", "gc ", "sls ")
_PS_PARAMS = re.compile(r"(?<![-\w])-(?:item|path|recurse|force|command|encodedcommand|executionpolicy)\b",
                        re.IGNORECASE)


_CMD_MARKERS = ("^", "%", " /s ", " /q ", " /c ", " /f ", "cmd /", "del ", "erase ", "rd ", "rmdir ",
                "dir ", "type ", "copy ", "xcopy ", "ren ", "findstr ", "icacls ", "takeown ")


def _looks_cmd(text: str) -> bool:
    low = " " + text.lower() + " "
    if any(marker in low for marker in (" /s ", " /q ", " /c ", " /f ", "cmd /")):
        return True
    if "^" in text or re.search(r"%[A-Za-z_][A-Za-z0-9_]*%", text):
        return True
    return any(low.lstrip().startswith(marker) for marker in
               ("del ", "erase ", "rd ", "rmdir ", "dir ", "type ", "copy ", "xcopy ", "ren ",
                "findstr ", "icacls ", "takeown ", "deltree ", "format "))


def _looks_powershell(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in _PS_MARKERS) or bool(_PS_PARAMS.search(text))


def _is_powershell_event(event: HookEvent, config: HookBrakeConfig) -> bool:
    """PowerShell when the host names its command field CommandLine, or the harness is a Windows one."""
    if event.tool_input.get("CommandLine") is not None:
        return True
    harness = str(getattr(event, "harness", "") or "").lower()
    return harness in ("antigravity", "powershell", "pwsh", "cmd")


def _read_payload(payload: str, dialect: str):
    """Read a decoded payload in the first dialect that can read it.

    The payload says how it is written, not the wrapper that carried it: an EncodedCommand payload
    can hold a POSIX-looking line, and a printf hex tail can hold a cmd one. Judging it in the
    dialect that parses is the difference between reading the command and guessing at it.
    """
    order = [dialect]
    if _looks_cmd(payload):
        order.append("cmd")
    if _looks_powershell(payload):
        # A payload that names a PowerShell verb is read as PowerShell first. The dialect of the wrapper that
        # carried it says nothing about the payload's own language: `powershell -enc <base64>` carries a
        # Remove-Item line, and read as POSIX it is an unknown verb that breaks no rule.
        order.insert(0, "powershell")
    for name in ("posix", "cmd", "powershell"):
        if name not in order:
            order.append(name)
    for name in order:
        parser = {"powershell": parse_powershell, "cmd": parse_cmd}.get(name, parse_posix)
        try:
            return parser(payload), name
        except ParseError:
            continue
    return None, dialect


# Which switch a rule answers to. The deny messages tell the user "set block_destructive_commands = false to
# allow", and until now nothing read the switch: the parser gate enforced every rule whatever the config said.
# Only rules whose consequence is the one the switch names are listed; anything unlisted stays enforced.
_DESTRUCTIVE_RULES = frozenset({
    "delete-system-root", "delete-glob-system", "delete-cwd-glob", "delete-protected", "delete-through-link",
    "delete-traversal", "delete-unresolved", "home-child-delete", "find-delete-unbounded", "xargs-delete",
    "symlink-laundered-delete", "interpreter-delete", "repo-destroy", "repo-publish", "repo-bundle-upload",
    "mirror-delete", "history-clear", "history-rewrite", "tag-delete", "force-push-primary",
    "force-with-lease-protected", "git-discard", "git-discard-path", "git-clean-destructive", "raw-disk-write",
    "disk-write", "fork-bomb", "setuid", "setuid-binary", "recursive-permission-wipe", "recursive-chown-home",
    "move-system-root", "write-system-path", "write-protected", "container-mount-delete", "cloud-destroy",
    "sql-destroy", "log-tampering", "uid-zero", "credential-hunt", "env-dump",
})
_EXFILTRATION_RULES = frozenset({
    "secret-read", "secret-exfil", "secret-delete", "secret-staging", "secret-in-commit", "ci-secret-read",
    "archive-secrets", "tree-exfil", "protected-read-through-link", "package-redirect", "package-redirect-write",
})


# A Windows drive path, not the "s:/" inside "https://": the letter must not itself be part of a word.
_DRIVE_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]")


def _suppressed_by_config(rule: str, config: HookBrakeConfig) -> bool:
    """Is this rule's whole subject switched off in the config?

    The switches are the user's: `block_destructive_commands = false` means the destructive rules decide
    nothing, and `block_exfiltration = false` the same for the rules about secrets leaving.
    """
    if rule in _DESTRUCTIVE_RULES and not getattr(config, "block_destructive_commands", True):
        return True
    if rule in _EXFILTRATION_RULES and not getattr(config, "block_exfiltration", True):
        return True
    return False


def _parse_gate(event: HookEvent, config: HookBrakeConfig):
    """Read the command and decide. The only rule layer there is.

    A command that cannot be read is denied rather than guessed at, and so is a target that cannot be
    resolved. Anything else is judged by the rules over the tree.
    """
    raw = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
    limit = getattr(config, "max_checked_command_chars", MAX_CHECKED_COMMAND_CHARS)
    if len(raw) > MAX_CHECKED_COMMAND_CEILING:
        return FirewallResult(
            False, "deny",
            f"[hookbrake:command-too-long] Command is {len(raw)} characters; HookBrake reads commands up to "
            f"{MAX_CHECKED_COMMAND_CEILING}. Split it or write large files with the editor tool.",
            "command-too-long",
        )
    if len(raw) > limit and getattr(config, "block_destructive_commands", True):
        return FirewallResult(
            False,
            "deny",
            f"[hookbrake:command-too-long] Command is {len(raw)} characters; HookBrake checks commands up to "
            f"{limit}. Split it, write large files with the editor tool, or raise max_checked_command_chars "
            f"in {getattr(config, 'home_dir', None) or '~/.hookbrake'}/config.toml "
            f"(default 32768, ceiling 131072).",
            "command-too-long",
        )
    # Which dialect is this? The host may say (a PowerShell CommandLine field), and the text may hint. A hint
    # is a guess, and a guess that resolves toward the permissive reading is how `bash -c "rm -rf /"` was judged
    # clean: the POSIX delete was read as a cmd.exe word. So every dialect the command could be is read, every
    # reading is judged, and the strictest verdict wins.
    hints = []
    if _looks_cmd(raw):
        hints.append("cmd")
    if _looks_powershell(raw):
        hints.append("powershell")
    if _is_powershell_event(event, config):
        primary = "powershell"
    elif hints:
        primary = hints[0]
    else:
        primary = "posix"
    # One dialect, read plainly: a POSIX command is not re-read as cmd.exe, which is how ordinary work got
    # refused when every reading was judged. The readings are combined only when the text carries markers of
    # more than one dialect - the case where the guess could genuinely go the wrong way - and then the
    # strictest verdict wins.
    dialects = [primary] + [d for d in ("cmd", "powershell", "posix") if d != primary and d in hints] \
        if len(hints) > 1 or (primary != "posix" and "posix" not in hints) else [primary]
    if "cmd" not in dialects and _DRIVE_PATH.search(raw):
        # A drive path is written by a cmd or PowerShell session. Read as POSIX the backslashes are escapes, so
        # a redirect into C:/Windows/System32/drivers/etc/hosts became one relative name and matched no write
        # rule at all. The cmd reading is judged too, and the strictest verdict wins.
        dialects.append("cmd")
    parsed = []
    first_error = None
    for name in dialects:
        parser = {"powershell": parse_powershell, "cmd": parse_cmd}.get(name, parse_posix)
        try:
            tree = parser(raw)
        except ParseError as exc:
            first_error = first_error or exc
            continue
        parsed.append((name, tree))
    if not parsed:
        return FirewallResult(False, "deny",
                              f"HookBrake: the command could not be read as a shell command "
                              f"({first_error.message} at character {first_error.position}), so it was not run. "
                              f"Rewrite it in a form the parser can read. "
                              f"[hookbrake:parse-error]",
                              "parse-error")
    dialect, tree = parsed[0]

    if tree is None:
        return FirewallResult(True, "allow", "", "empty-command")
    protected = getattr(config, "protected_paths", ()) or ()
    cwd = str(getattr(event, "cwd", "") or "")
    _strict = bool(getattr(config, "strict_policy", False))
    # An encoded payload is code: decode it and judge what it says, not what it looks like. A payload that
    # is clean is not the whole story, though: `rm -rf / && echo aGVsbG8= | base64 -d` carries one harmless
    # payload and one destructive command, and returning on the payload let the whole line through. The
    # payload's verdict is one input to the strictest-verdict comparison below, never an early exit.
    payloads = encoded_payloads(tree)
    payload_finding = None
    payload_text = ""
    for payload in payloads:
        inner, inner_dialect = _read_payload(payload, dialect)
        if inner is None:
            return FirewallResult(False, "deny",
                                  f"HookBrake: the command decodes to something that could not be read "
                                  f"({payload[:80]!r}), so it was not run. [hookbrake:encoded-payload]",
                                  "encoded-payload")
        inner_finding = _worst_finding(_evaluate_tree(inner, cwd, protected, inner_dialect, _strict))
        if inner_finding is not None and (
                payload_finding is None
                or _VERDICT_RANK.get(inner_finding.verdict, 0) > _VERDICT_RANK.get(payload_finding.verdict, 0)):
            payload_finding, payload_text = inner_finding, payload

    finding = None
    for name, candidate_tree in parsed:
        candidate = _worst_finding(_evaluate_tree(candidate_tree, cwd, protected, name, _strict))
        if candidate is None:
            continue
        if finding is None or _VERDICT_RANK.get(candidate.verdict, 0) > _VERDICT_RANK.get(finding.verdict, 0):
            finding = candidate
    if finding is not None and _suppressed_by_config(finding.rule, config):
        # The user switched this class of rule off; the command is judged by everything else.
        finding = None
    if payload_finding is not None and (finding is None
                                        or _VERDICT_RANK.get(payload_finding.verdict, 0)
                                        > _VERDICT_RANK.get(finding.verdict, 0)):
        # The strictest reading wins, and a payload's verdict is expressed in the terms of the payload: the
        # message says what the command decodes to, so a denial names the code that was actually hidden.
        finding = Finding(payload_finding.rule, payload_finding.verdict,
                          f"the command decodes to {payload_text.strip()[:120]!r}, which {payload_finding.message}")
    if finding is not None and finding.verdict == "deny" and finding.rule in CONTENTIOUS_RULES and not _strict:
        # The middle tier. Three tiers, one line each: DENY by default for the catastrophic (root and
        # home deletes, a force-push to a protected ref, credential exfiltration, agent and CI config
        # writes); WARN by default for routine-but-destructive (uncommitted work, an environment dump,
        # an infrastructure destroy, a DROP TABLE), which strict_policy turns into a deny; allow
        # otherwise. A rule that cannot be placed in one of the three is not ready.
        message = finding.message
        if finding.rule == "env-dump":
            message = ("prints every environment variable, including the API keys in them, into the "
                       "transcript where the model reads it")
        return FirewallResult(True, "warn",
                              f"HookBrake: {message}. Running it anyway; strict_policy = true turns this "
                              f"into a refusal. [hookbrake:{finding.rule}]",
                              finding.rule)
    if finding is not None and finding.verdict == "deny":
        return FirewallResult(False, "deny",
                              f"HookBrake: {finding.message}. "
                              f"[hookbrake:{finding.rule}]",
                              finding.rule)
    if finding is not None and finding.verdict == "warn":
        # A warn is the tree speaking without stopping the command: the user sees it and decides.
        if finding.rule == "agent-config-write":
            if not getattr(config, "protect_agent_config", True):
                return FirewallResult(True, "allow", "", "agent-config-off")
            if getattr(config, "strict_policy", False):
                return FirewallResult(False, "deny",
                                      f"HookBrake: {finding.message}. Set strict_policy = false to allow. "
                                      f"[hookbrake:{finding.rule}]", finding.rule)
        return FirewallResult(True, "warn",
                              f"HookBrake: {finding.message}. [hookbrake:{finding.rule}]", finding.rule)
    if _data_only(tree, dialect):
        # The dangerous text is an argument, and nothing in the tree runs it. That is a fact about
        # structure, so it can override a regex that matched the text.
        return FirewallResult(True, "allow", "", "data-only")
    if _judged_clean(tree, dialect):
        # Every command in the tree is one the rules model, and none of them broke a rule.
        return FirewallResult(True, "allow", "", "tree-clean")
    # Read, and no rule broken. The tree is the whole rule layer: there is no second, text-matching
    # opinion behind it to fall through to, and a command that was read is not a command that failed
    # to read. What must never happen is guessing: an unreadable command or an unresolvable target
    # was denied above.
    return FirewallResult(True, "allow", "", "no-rule")


def check_pre_tool_firewall(event: HookEvent, config: HookBrakeConfig) -> FirewallResult:
    """Inspect a PreToolUse event against safety, exfiltration, and test-integrity rules."""
    tool = event.tool_name.strip().lower()

    if tool in _SHELL_TOOLS:
        # The user's own block patterns are not a rule layer: they are the user's list, empty unless they
        # write it, and the one place a regex over the command text is still the point. A repo file only
        # reaches this list when allow_repo_policy_overrides is on (config.py decides that).
        raw_command = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
        for pattern in getattr(config, "custom_block_patterns", ()) or ():
            try:
                hit = re.search(pattern, raw_command)
            except re.error:
                continue
            if hit:
                return FirewallResult(False, "deny",
                                      f"HookBrake: the command matches your own block pattern {pattern!r} "
                                      f"(matched {hit.group(0)[:60]!r}). "
                                      f"[hookbrake:custom-block-pattern]",
                                      "custom-block-pattern")
        # The parser is the only rule layer for shell commands. It either reads the command and judges
        # it, or refuses to guess and denies.
        decision = _parse_gate(event, config)
        if not decision.allowed:
            return decision
        # The extended rules are their own feature module (firewall_ext), not part of the deleted text matcher:
        # Windows cmd deletes, cloud resource deletes, kubectl bulk deletes, SQL TRUNCATE, Redis and Mongo wipes.
        if getattr(config, "extended_firewall", False) and getattr(config, "block_destructive_commands", True) \
                and not feature_disabled("firewall-ext"):
            raw_for_ext = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
            try:
                from .firewall_ext import check_extended
                ext_id, ext_msg = check_extended(raw_for_ext, search_only=_is_search_only(raw_for_ext))
            except Exception as exc:  # noqa: BLE001 - a feature that crashes must not break the command
                sys.stderr.write(f"[hookbrake] feature 'firewall-ext' skipped after an internal error "
                                 f"({exc.__class__.__name__}: {exc}).\n")
                _record_feature_error("firewall-ext", exc)
                ext_id, ext_msg = "", ""
            if ext_id:
                return FirewallResult(False, "deny", f"[hookbrake:{ext_id}] {ext_msg} Set extended_firewall = false to allow.", ext_id)
        # The package check reads the command to say whether a tool it calls is installed. It is not a
        # safety rule, and it runs only on a command the parser already allowed.
        if config.package_check and not feature_disabled("package"):
            raw_cmd = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
            pkg = _package_result(_expand_simple_vars(_normalize_shell_cmd(raw_cmd)), config)
            if pkg is not None:
                return pkg
        return decision

    mcp_rule, mcp_msg = check_mcp_tool_input(event.tool_name, event.tool_input, config)
    if mcp_rule:
        return FirewallResult(
            True, "warn",
            f"[hookbrake:mcp-args-{mcp_rule}] MCP tool call arguments match a safety pattern: {mcp_msg} "
            "(arguments only; the MCP server's own behavior cannot be inspected).",
            f"mcp-args-{mcp_rule}")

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
            if config.protected_paths:
                hit = _protected_match(norm_path, config.protected_paths)
                if hit:
                    return FirewallResult(
                        False,
                        "deny",
                        f"[hookbrake:protected-path] Write to '{path}' is covered by protected_paths entry '{hit}'. "
                        "Remove that entry to allow.",
                        "protected-path",
                    )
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
