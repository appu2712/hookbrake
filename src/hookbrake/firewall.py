"""PreToolUse blast-radius firewall, exfiltration blocker, and test-integrity guard."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass
from typing import List, Tuple

from .adapters import HookEvent
from .config import HookBrakeConfig
from .syntax.parse import ParseError, parse_posix
from .syntax.cmd import parse_cmd
from .syntax.ps import parse_powershell
from .syntax.decode import encoded_payloads
from .syntax.rules import (data_only as _data_only, evaluate as _evaluate_tree,
                           judged_clean as _judged_clean, worst as _worst_finding)
from .features import feature_disabled


def redact_secrets(*args, **kwargs):
    """Lazy import: the redactor's patterns take ~10 ms to compile and most commands never need them here."""
    from .redactor import redact_secrets as _impl

    return _impl(*args, **kwargs)


_SHELL_TOOLS = {"bash", "run_command", "run_shell_command", "shell", "execute_command", "terminal"}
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


class _LinearPowerShellRm:
    """Original: TRIGGER [^\\n]* (FLAG [^\\n]* TARGET | TARGET [^\\n]* FLAG). Per line, only the first trigger
    matters, and the line tail must hold both a flag and a target (flag and target cannot overlap)."""

    def search(self, cmd: str):
        for line in cmd.split("\n"):
            m = _PS_TRIGGER.search(line)
            if m is None:
                continue
            if _PS_FLAG.search(line, m.end()) and _PS_TARGET.search(line, m.end()):
                return True
        return None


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



class _LinearChain:
    """Original shape: TRIGGER [^\\n]* REST. A trigger that contains whitespace may span lines, so the wildcard
    runs from the line where the trigger ENDS. All trigger ends and REST starts are found once each; REST may
    start at the newline that closes the line."""

    def __init__(self, trigger: str, rest: str, flags: int = re.IGNORECASE):
        self.trigger = re.compile(trigger, flags)
        self.rest = re.compile(rest, flags)

    @staticmethod
    def _scan(rx, cmd):
        out = []
        pos = 0
        while True:
            m = rx.search(cmd, pos)
            if m is None:
                return out
            out.append((m.start(), m.end()))
            pos = m.start() + 1

    def search(self, cmd: str):
        trig = self._scan(self.trigger, cmd)
        if not trig:
            return None
        import bisect
        starts = [sp[0] for sp in self._scan(self.rest, cmd)]
        if not starts:
            return None
        newlines = [i for i, ch in enumerate(cmd) if ch == "\n"]
        for _, end in trig:
            k = bisect.bisect_left(newlines, end)
            line_end = newlines[k] if k < len(newlines) else len(cmd)
            i = bisect.bisect_left(starts, end)
            if i < len(starts) and starts[i] <= line_end:
                return True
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


class _LinearPipeToShell:
    """(curl|wget|iwr|irm) ... '|' [wrappers] SHELL, inside one statement.

    Each trigger is tied to the pipes after it up to the end of its statement, and every pipe is checked,
    which is what catches `curl x | tee /tmp/a | bash`."""

    def search(self, cmd: str):
        pos = 0
        while True:
            t = _PIPE_TRIGGER.search(cmd, pos)
            if t is None:
                return None
            # Statement end is a newline only: the old pattern crossed ';', and this rule must never
            # match less than it did.
            end = cmd.find("\n", t.end())
            if end == -1:
                end = len(cmd)
            j = t.end()
            while j < end:
                if cmd[j] == "|" and _pipe_target_is_shell(cmd, j):
                    return True
                j += 1
            if end >= len(cmd):
                return None
            pos = end + 1


class _LinearCloudDestroy:
    def __init__(self):
        self.chains = [
            _LinearChain(r"\baws\s+s3\s+rm\b", r"--recursive"),
            _LinearChain(r"\baws\s+s3\s+rb\b", r"--force"),
            _LinearChain(r"\baws\s+s3\s+rm\b", r"\s-r\b"),
            _LinearChain(r"\bgcloud\s+\S+\s+\S*\s*delete\b", r"--quiet"),
        ]
        self.plain = re.compile(r"\bgsutil\s+(?:-m\s+)?rm\s+-r|\baz\s+group\s+delete\b", re.IGNORECASE)

    def search(self, cmd: str):
        if self.plain.search(cmd):
            return True
        for c in self.chains:
            if c.search(cmd):
                return True
        return None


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
        "destructive-rm-windows",
        re.compile(
            r"\brm\s+(?:(?:--(?:recursive|force|no-preserve-root)|--(?=\s)|-(?=[a-zA-Z]*[rfRF])[a-zA-Z]+)\s+)+"
            r"[\"']?(?:[A-Za-z]:[\\\\/](?:[\"']?(?=$|[\s;|&)>`<])|(?:Users|Windows|Program Files)(?:[\\\\/]|\b))|/[a-z](?=$|[\s/;|&)>`<]))", re.IGNORECASE),
        "Recursive force-delete of a Windows drive root or git-bash drive mount.",
    ),
    (
        "destructive-find-delete",
        re.compile(
            r"\bfind\s+(?:--\s+)?[\"']?(?:/(?:bin|boot|dev|etc|lib|lib64|opt|proc|root|sbin|sys|usr|var|home|Users|System|Library|Applications)(?:/\*?)?|/\*?)[\"']?(?=$|[\s;|&)>`<])[^;|\n]*\s-delete\b"
        ),
        "find -delete rooted at a top-level system or home-parent directory.",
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
        _LinearPowerShellRm(),
        "Recursive force-delete via PowerShell Remove-Item on drive/home/wildcard path.",
    ),
    (
        "fork-bomb",
        re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
        "Fork bomb pattern detected.",
    ),
    (
        "pipe-to-shell",
        _LinearPipeToShell(),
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


def check_mcp_tool_input(tool_name: str, tool_input, config=None) -> Tuple[str, str]:
    """Scan a serialized MCP tool call against the destructive rule sets and protected_paths. The hook
    cannot see an MCP server's code, but it can see the call's arguments; warn-tier always
    (semantics are the server's)."""
    if not _MCP_TOOL_RX.match(tool_name.strip()):
        return "", ""
    try:
        blob = json.dumps({"tool": tool_name, "input": tool_input}, default=str)[:MAX_CHECKED_COMMAND_CHARS]
    except (TypeError, ValueError):
        return "", ""
    for rule_id, pat, msg in _CATASTROPHIC_SHELL_RULES:
        if pat.search(blob):
            return rule_id, msg
    for rule_id, pat, msg in _STRICT_SHELL_RULES:
        if pat.search(blob):
            return rule_id, msg
    for rule_id, pat, msg in _WARN_SHELL_RULES:
        if pat.search(blob):
            return rule_id, msg
    if config is not None and getattr(config, "protected_paths", None):
        has_hint = bool(_DESTRUCTIVE_HINT.search(blob)) or bool(_MCP_DESTRUCTIVE_TOOL.search(tool_name))
        if has_hint:
            for raw in re.split(r"[\s;|&()<>'\"`{}\[\],:]+", blob):
                for tok in raw.split("=", 1):
                    tok = tok.strip()
                    if not tok or tok.startswith("-"):
                        continue
                    hit = _protected_match(tok, config.protected_paths)
                    if hit:
                        return "mcp-protected-path", (
                            f"MCP tool call touches '{tok}', covered by protected_paths entry '{hit[1]}'."
                        )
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

_NODE_MODULES_NPMRC = re.compile(r"(?:[^\s;|&<>]*/)?node_modules/(?:(?!\.\.(?:/|\s|$))[^\s/;|&<>]+/)*\.npmrc(?![\w.-])")
_NPMRC_TOKEN_SPLIT = re.compile(r"([\s;|&<>]+)")
_NPMRC_MAX_TOKEN = 512


def _exempt_node_modules_npmrc(cmd: str) -> str:
    """Replace a package's own node_modules/**/.npmrc path with a placeholder, one token at a time. The pattern never
    spans a whitespace or shell operator, so tokens are independent. A token longer than 512 characters is left
    unchanged, so the exemption is not applied and the stricter reading stays in force (fail closed, linear time)."""
    if ".npmrc" not in cmd or "node_modules/" not in cmd:
        return cmd
    parts = _NPMRC_TOKEN_SPLIT.split(cmd)
    for i in range(0, len(parts), 2):
        tok = parts[i]
        if ".npmrc" in tok and "node_modules/" in tok and len(tok) <= _NPMRC_MAX_TOKEN:
            parts[i] = _NODE_MODULES_NPMRC.sub("NODE_MODULES_PKG_NPMRC", tok)
    return "".join(parts)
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
    ("strict-cloud-destroy", _LinearCloudDestroy(), "Bulk cloud deletion command (strict policy)."),
    ("strict-docker-prune", re.compile(r"\bdocker\s+(?:system|volume)\s+prune\b|\bdocker\s+(?:image|container|builder)\s+prune\b[^\n]*(?:-a\b|--all)", re.IGNORECASE), "Docker prune removes images, containers or volumes (strict policy)."),
    ("strict-sql-drop", re.compile(r"\bDROP\s+(?:DATABASE|SCHEMA|TABLE)\b", re.IGNORECASE), "SQL DROP statement (strict policy)."),
    ("strict-env-dump", re.compile(r"(?:^|[;&|(]\s*|\bsudo\s+|\bcommand\s+|\bexec\s+)(?:/(?:usr/)?(?:local/)?bin/)?(?:printenv|env|export\s+-p|declare\s+-[xp]|compgen\s+-e|set)\s*(?:$|[;&)>]|\|(?!\s*(?:grep|egrep|fgrep|rg)\s+(?:-[A-Za-uw-z]+\s+)*['\"]?\w))"), "Environment dump would print every variable (strict policy)."),
    ("strict-env-dump", re.compile(r"/proc/(?:self|\d+|thread-self)/environ\b"), "Reading the process environment would print every variable (strict policy)."),
    ("strict-env-dump", _LinearChain(r"\b(?:python\d*|node|ruby|perl|php)\b", r"(?:os\.environ(?!\s*\[|\.get\b|\.setdefault\b)|process\.env(?!\.\w|\s*\[)|\bENV\.(?:to_h|to_a|each|inspect)|%ENV\b|\bgetenv\(\s*\))", 0), "Dumping the whole environment from a script (strict policy)."),
]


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


def _deescape_shell(cmd: str) -> str:
    """Shell-style backslash removal (r\\m -> rm), so backslash-broken keywords still reach the rules.
    Single quotes are literal; inside double quotes a backslash only escapes $ ` " \\ and newline."""
    out = []
    i = 0
    sq = False
    dq = False
    while i < len(cmd):
        c = cmd[i]
        if sq:
            out.append(c)
            if c == "'":
                sq = False
            i += 1
        elif c == "'" and not dq:
            out.append(c)
            sq = True
            i += 1
        elif c == '"' and not sq:
            out.append(c)
            dq = not dq
            i += 1
        elif c == "\\" and i + 1 < len(cmd):
            nxt = cmd[i + 1]
            if dq and nxt not in '$`"\\\n':
                out.append(c)
                out.append(nxt)
            else:
                out.append(nxt)
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


_SYSTEM_ROOTS = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/opt", "/proc", "/root",
                 "/sbin", "/sys", "/usr", "/var", "/home", "/Users", "/System", "/Library", "/Applications")


_REDIRECT_TARGET = re.compile(r"(?:^|[^0-9&>])>>?\s*([^\s;&|<>]+)")
# Device files are legitimate redirect targets, not system files.
_REDIRECT_SAFE_PREFIXES = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "/dev/fd/")
# Roots where a redirect can break the machine or the shell itself. Deliberately narrower than
# _SYSTEM_ROOTS: /home and /Users are where people work, and writing there is normal.
_REDIRECT_ROOTS = ("/etc", "/bin", "/sbin", "/usr", "/lib", "/lib64", "/boot", "/proc", "/sys",
                   "/System", "/Library", "/Applications", "/root", "/var/lib")


def _check_system_redirect(cmd: str):
    """Target of a '>' or '>>' redirect that resolves inside a top-level system directory."""
    for m in _REDIRECT_TARGET.finditer(cmd):
        target = m.group(1).strip("'\"")
        if not target or target.startswith("&") or target in ("/dev/null", "-"):
            continue
        if any(target.startswith(p) for p in _REDIRECT_SAFE_PREFIXES):
            continue
        if not (target.startswith(("/", "~", "."))):
            continue
        try:
            norm = os.path.normpath(os.path.expanduser(target))
        except (OSError, ValueError):
            continue
        roots = {os.path.normpath(r) for r in _REDIRECT_ROOTS}
        if norm == os.path.normpath("/") or norm in roots or any(
                norm.startswith(r + os.sep) or norm.startswith(r + "/") for r in roots):
            return target
    return None


def _check_rm_traversal(cmd: str):
    """Target of an rm -rf command whose normalized path is root or a top-level system directory
    (catches traversal forms like /tmp/../etc that the literal patterns do not)."""
    for seg in re.split(r"[;&|\n]+", cmd):
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError:
            continue
        if not toks or os.path.basename(toks[0]) != "rm":
            continue
        letters = "".join(t.lstrip("-") for t in toks[1:] if t.startswith("-"))
        if not (re.search(r"[rR]", letters) and "f" in letters):
            continue
        for t in toks[1:]:
            if t.startswith("-"):
                continue
            norm = os.path.normpath(os.path.expanduser(t))
            # Compare normalised forms on both sides: Windows turns "/etc" into "\\etc",
            # so the POSIX literals in _SYSTEM_ROOTS never match there.
            if norm == os.path.normpath("/") or norm in {os.path.normpath(r) for r in _SYSTEM_ROOTS}:
                return t
    return None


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


def _check_protected_shell(cmd: str, config: HookBrakeConfig):
    """(token, pattern) when a command with a destructive/write verb touches a protected path."""
    if not config.protected_paths or not _DESTRUCTIVE_HINT.search(cmd):
        return None
    for raw in re.split(r"[\s;|&()<>'\"`]+", cmd):
        for tok in raw.split("=", 1):
            if not tok or tok.startswith("-"):
                continue
            hit = _protected_match(tok, config.protected_paths)
            if hit:
                return tok, hit
    return None


def _check_force_push_primary(cmd: str) -> bool:
    # `git -C repo push ...` and `git -c k=v push ...` put options between git and push.
    if not re.search(r"\bgit\b[^;&|\n]*?\bpush\b", cmd):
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
    return has_plus_primary or (has_force_flag and targets_primary) or _deletes_primary_branch(tokens)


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


def _extended_rule(cmd: str):
    """Optional extra rules. Any internal error means 'no opinion'."""
    try:
        from .firewall_ext import check_extended

        rid, msg = check_extended(cmd, search_only=_is_search_only(cmd))
        return (rid, msg) if rid else None
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[hookbrake] feature 'firewall-ext' skipped after an internal error ({exc.__class__.__name__}: {exc}).\n")
        return None


def _package_result(cmd: str, config: HookBrakeConfig):
    """Optional package-existence check. Any internal error means 'no opinion' and the command goes on."""
    try:
        from .packagecheck import find_missing_packages, find_unverifiable_installs, package_message, unverifiable_message

        missing = find_missing_packages(cmd, config)
        if not missing:
            unverifiable = find_unverifiable_installs(cmd)
            if unverifiable:
                return FirewallResult(True, "warn", unverifiable_message(unverifiable), "package-unverifiable-source")
            return None
        block = bool(config.package_check_block)
        return FirewallResult(not block, "deny" if block else "warn", package_message(missing), "package-not-found")
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[hookbrake] feature 'package' skipped after an internal error ({exc.__class__.__name__}: {exc}).\n")
        return None


_PS_MARKERS = ("get-", "set-", "remove-", "invoke-", "new-", "out-file", "$env:", "-item",
               "-path", "-recurse", "-force", "iex ", "iwr ", "irm ", "ri ", "gc ", "sls ")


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
    return any(marker in low for marker in _PS_MARKERS)


def _is_powershell_event(event: HookEvent, config: HookBrakeConfig) -> bool:
    """PowerShell when the host names its command field CommandLine, or the harness is a Windows one."""
    if not getattr(config, "parser_powershell", False):
        return False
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
        order.append("powershell")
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


def _parse_gate(event: HookEvent, config: HookBrakeConfig):
    """Read the command as a POSIX command line when parser_posix is on.

    Returns a deny when the command cannot be read (fail closed), otherwise None and the rest of the
    checks run as before. The tree is not yet used to decide anything: rules over the tree land with
    the resolver, and until then this gate only makes "cannot be read" an explicit answer instead of
    a silent pass.
    """
    raw = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
    limit = getattr(config, "max_checked_command_chars", MAX_CHECKED_COMMAND_CHARS)
    if len(raw) > limit:
        return None  # the length cap has its own denial and its own message
    if _is_powershell_event(event, config):
        dialect = "powershell"
    elif getattr(config, "parser_cmd", False) and _looks_cmd(raw):
        dialect = "cmd"
    else:
        dialect = "posix"
    parse = {"powershell": parse_powershell, "cmd": parse_cmd}.get(dialect, parse_posix)
    try:
        tree = parse(raw)
    except ParseError as exc:
        return FirewallResult(False, "deny",
                              f"HookBrake: the command could not be read as a shell command "
                              f"({exc.message} at character {exc.position}), so it was not run. "
                              f"Rewrite it, or set parser_posix = false to go back to text matching. "
                              f"[hookbrake:parse-error]",
                              "parse-error")

    if tree is None:
        return FirewallResult(True, "allow", "", "empty-command")
    protected = getattr(config, "protected_paths", ()) or ()
    cwd = str(getattr(event, "cwd", "") or "")
    # An encoded payload is code: decode it and judge what it says, not what it looks like.
    payloads = encoded_payloads(tree)
    for payload in payloads:
        inner, inner_dialect = _read_payload(payload, dialect)
        if inner is None:
            return FirewallResult(False, "deny",
                                  f"HookBrake: the command decodes to something that could not be read "
                                  f"({payload[:80]!r}), so it was not run. [hookbrake:encoded-payload]",
                                  "encoded-payload")
        inner_finding = _worst_finding(_evaluate_tree(inner, cwd, protected, inner_dialect))
        if inner_finding is not None and inner_finding.verdict == "deny":
            return FirewallResult(False, "deny",
                                  f"HookBrake: the command decodes to {payload.strip()[:120]!r}, which "
                                  f"{inner_finding.message}. [hookbrake:{inner_finding.rule}]",
                                  inner_finding.rule)

    if payloads:
        # Every payload was decoded and judged clean, and the payload is what runs: the text of the
        # outer command is not the command.
        return FirewallResult(True, "allow", "", "encoded-payload-clean")

    finding = _worst_finding(_evaluate_tree(tree, cwd, protected, dialect))
    if finding is not None and finding.verdict == "deny":
        return FirewallResult(False, "deny",
                              f"HookBrake: {finding.message}. "
                              f"Set parser_posix = false to go back to text matching. "
                              f"[hookbrake:{finding.rule}]",
                              finding.rule)
    if _data_only(tree, dialect):
        # The dangerous text is an argument, and nothing in the tree runs it. That is a fact about
        # structure, so it can override a regex that matched the text.
        return FirewallResult(True, "allow", "", "data-only")
    if _judged_clean(tree, dialect):
        # Every command in the tree is one the rules model, and none of them broke a rule. The text
        # rules matched the words of a command that was read and judged, so the tree decides.
        return FirewallResult(True, "allow", "", "tree-clean")
    return None


def check_pre_tool_firewall(event: HookEvent, config: HookBrakeConfig) -> FirewallResult:
    """Inspect a PreToolUse event against safety, exfiltration, and test-integrity rules."""
    tool = event.tool_name.strip().lower()

    if tool in _SHELL_TOOLS and (getattr(config, "parser_posix", False)
                                 or getattr(config, "parser_powershell", False)
                                 or getattr(config, "parser_cmd", False)):
        parsed = _parse_gate(event, config)
        if parsed is not None:
            return parsed

    if tool in _SHELL_TOOLS:
        raw_cmd = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
        cmd = _expand_simple_vars(_normalize_shell_cmd(raw_cmd))
        # A package's own .npmrc under node_modules is not the user's credential file (a ".." segment keeps the check).
        cmd = _exempt_node_modules_npmrc(cmd)
        # Backslash-broken keywords (r\\m): also scan the shell-de-escaped variant. The original text is
        # kept as the first variant because Windows-style paths legitimately contain backslashes.
        _deesc = _deescape_shell(cmd)
        _variants = (cmd,) if _deesc == cmd else (cmd, _deesc)
        limit = getattr(config, "max_checked_command_chars", MAX_CHECKED_COMMAND_CHARS)
        if len(cmd) > limit and (config.block_destructive_commands or config.block_exfiltration):
            return FirewallResult(
                False,
                "deny",
                f"[hookbrake:command-too-long] Command is {len(cmd)} characters; HookBrake checks commands up to {limit}. "
                "Split it, write large files with the editor tool, or raise max_checked_command_chars in "
                "~/.hookbrake/config.toml (default 32768, ceiling 131072).",
                "command-too-long",
            )
        if config.block_destructive_commands:
            for rule_id, pat, msg in _CATASTROPHIC_SHELL_RULES:
                if any(pat.search(t) for t in _variants):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg}", rule_id)
            if _check_force_push_primary(cmd):
                return FirewallResult(
                    False,
                    "deny",
                    "[hookbrake:force-push-primary] Force-push to, or deletion of, the primary branch (main/master).",
                    "force-push-primary",
                )
        if config.block_destructive_commands:
            trav = next((_check_rm_traversal(t) for t in _variants if _check_rm_traversal(t) is not None), None)
            if trav is not None:
                return FirewallResult(
                    False,
                    "deny",
                    f"[hookbrake:destructive-rm-traversal] rm target '{trav}' resolves to root or a system directory.",
                    "destructive-rm-traversal",
                )
        red = next((_check_system_redirect(t) for t in _variants if _check_system_redirect(t) is not None), None)
        if red is not None and config.block_destructive_commands:
            return FirewallResult(
                False, "deny",
                f"[hookbrake:destructive-redirect] Blocked redirect into the system file '{red}'. "
                "Write it somewhere you own, or do it outside the agent.",
                "destructive-redirect",
            )
        hit = next((_check_protected_shell(t, config) for t in _variants if _check_protected_shell(t, config) is not None), None)
        if hit is not None:
            return FirewallResult(
                False,
                "deny",
                f"[hookbrake:protected-path] Command can delete or overwrite '{hit[0]}', which is covered by "
                f"protected_paths entry '{hit[1]}'. Remove that entry (hookbrake config unset protected_paths) to allow.",
                "protected-path",
            )
        _ac = next((_r for _r in (_check_agent_config(t, config) for t in _variants) if _r), None)
        if _ac:
            if config.strict_policy:
                return FirewallResult(
                    False, "deny",
                    f"[hookbrake:{_ac}] Command can modify an AI-agent or MCP config file. "
                    "Set protect_agent_config = false to allow.", _ac)
            return FirewallResult(
                True, "warn",
                f"[hookbrake:{_ac}] Command can modify an AI-agent or MCP config file; review before running. "
                "Set protect_agent_config = false to silence, or strict_policy = true to block.", _ac)
        if config.strict_policy:
            for rule_id, pat, msg in _STRICT_SHELL_RULES:
                if rule_id == "strict-sql-drop" and _is_search_only(cmd):
                    continue
                if any(pat.search(t) for t in _variants):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg} Set strict_policy = false to allow.", rule_id)
        if config.extended_firewall and config.block_destructive_commands and not feature_disabled("firewall-ext"):
            ext = next((_extended_rule(t) for t in _variants if _extended_rule(t)), None)
            if ext:
                return FirewallResult(False, "deny", f"[hookbrake:{ext[0]}] {ext[1]} Set extended_firewall = false to allow.", ext[0])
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
                if any(pat.search(t) for t in _variants):
                    return FirewallResult(False, "deny", f"[hookbrake:{rule_id}] {msg}", rule_id)
        for rule_id, pat, msg in _WARN_SHELL_RULES:
            if any(pat.search(t) for t in _variants):
                return FirewallResult(True, "warn", f"[hookbrake:{rule_id}] {msg}", rule_id)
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

        if config.package_check and not feature_disabled("package"):
            pkg = _package_result(cmd, config)
            if pkg is not None:
                return pkg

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
