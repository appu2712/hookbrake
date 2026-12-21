"""What a command is, in words a rule can use.

A rule asks "is this a recursive force delete of a protected path", not "does this text match
rm\\s+-rf". This module turns the words of a Command into a canonical verb class, its flags with
their declared arity, and its operands - peeling the wrappers that only pass a command through
(sudo, env, xargs, nohup, time, command, exec, timeout, doas).

An unknown flag on a known verb is not a wildcard: `rm --weird /etc/passwd` is still a delete of
/etc/passwd, because the rule reads the operand rather than the flag.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Sequence, Tuple

from .lexer import Word
from .parse import Command

# wrapper verbs: they run the command that follows them
WRAPPERS = {"sudo", "doas", "env", "nice", "ionice", "nohup", "time", "command", "exec", "builtin",
            "call", "wsl",
            "stdbuf", "timeout", "chronic", "setsid", "unbuffer", "xargs", "env"}
# `script` is deliberately not a wrapper: `script -qc '<command>' /dev/null` runs its argument as
# code, so peeling it would hide the command it runs (rules._check_inline_script reads it instead).

# wrappers whose own flags take a value, so the next word is not the command
WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "-g", "-p", "-C", "-h", "-r", "-t", "-U", "--user", "--group"},
    "env": {"-u", "-C", "--unset", "--chdir", "-S", "--split-string"},
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "-n", "-p", "-t"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "xargs": {"-n", "-I", "-P", "-L", "-d", "-E", "-s", "-a"},
    "script": {"-c", "-qc", "-q", "-t", "-a", "-f", "-e"},
    "wsl": {"-d", "--distribution", "-u", "--user", "--cd", "--exec"},
    "stdbuf": {"-i", "-o", "-e"},
}

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "ash", "busybox"}
INTERPRETERS = {"python", "python2", "python3", "perl", "ruby", "node", "nodejs", "php", "lua",
                "pwsh", "powershell", "cmd", "cmd.exe", "osascript", "Rscript", "deno", "bun",
                "iex", "invoke-expression"}
NET_FETCH = {"curl", "wget", "fetch", "aria2c", "http", "https", "xh", "iwr", "invoke-webrequest",
             "invoke-restmethod", "irm", "nc", "netcat", "ncat", "socat", "scp", "rsync"}
NET_UPLOAD = {"curl", "wget", "scp", "rsync", "sftp", "ftp", "nc", "ncat", "socat", "aws", "gsutil",
              "az", "rclone", "gh", "hub"}

# clients that take SQL on their command line: the argument is a statement, not shell text
SQL_VERBS = {"psql", "mysql", "mariadb", "sqlite3", "sqlcmd", "usql"}

# verb classes: (dialect-agnostic name) -> the verbs that mean it, per dialect family
DELETE_VERBS = {"rm", "unlink", "shred", "rmdir", "del", "erase", "rd", "sdelete", "trash"}
DELETE_PS = {"remove-item", "ri", "del", "erase", "rm", "rmdir", "rd", "clear-content", "clc"}
DELETE_CMD = {"del", "erase", "rd", "rmdir", "deltree", "format"}
READ_VERBS = {"cat", "head", "tail", "less", "more", "tac", "nl", "bat", "strings", "xxd", "od",
              "type", "get-content", "gc",
              "base64", "gzip", "zip", "tar", "cp", "mv", "install", "scp", "rsync", "awk", "sed",
              "grep", "rg", "cut", "sort", "uniq", "tr", "jq", "yq", "openssl", "gpg", "docker",
              "kubectl", "find", "python", "python3", "perl", "ruby", "node", "curl", "wget"}
READ_PS = {"get-content", "gc", "cat", "type", "select-string", "sls", "findstr", "copy-item",
           "cp", "cpi", "move-item", "mi", "mv", "compress-archive", "expand-archive"}
WRITE_VERBS = {"tee", "cp", "mv", "install", "dd", "truncate", "touch", "mkdir", "ln", "rsync",
               "chmod", "chown", "sed", "perl", "python", "python3", "ruby", "node"}
WRITE_PS = {"set-content", "sc", "add-content", "ac", "out-file", "copy-item", "move-item",
            "new-item", "ni", "tee-object", "export-csv", "convertto-json"}

# flags that take a value, per canonical verb; anything else is a boolean flag
FLAG_ARITY: Dict[str, Dict[str, int]] = {
    "rm": {"--interactive": 0, "--one-file-system": 0, "--no-preserve-root": 0},
    "cp": {"-t": 1, "--target-directory": 1, "-S": 1, "--suffix": 1},
    "mv": {"-t": 1, "--target-directory": 1, "-S": 1, "--suffix": 1},
    "dd": {k: 1 for k in ("if", "of", "bs", "count", "seek", "skip", "conv", "status")},
    "curl": {"-o": 1, "--output": 1, "-H": 1, "--header": 1, "-d": 1, "--data": 1, "-X": 1,
             "--data-binary": 1, "--data-raw": 1, "--form": 1, "--json": 1,
             "--request": 1, "-u": 1, "--user": 1, "-T": 1, "--upload-file": 1, "-F": 1},
    "wget": {"-O": 1, "--output-document": 1, "--header": 1, "-P": 1, "--directory-prefix": 1},
    "git": {"-C": 1, "-c": 1, "--git-dir": 1, "--work-tree": 1},
    "find": {"-name": 1, "-type": 1, "-path": 1, "-maxdepth": 1, "-exec": 1, "-execdir": 1,
             "-delete": 0, "-newer": 1, "-size": 1, "-mtime": 1},
    "sed": {"-e": 1, "-f": 1, "-i": 0, "--in-place": 0},
    "tar": {"-f": 1, "-C": 1, "--file": 1, "--directory": 1, "-x": 0, "-c": 0, "-t": 0},
    "chmod": {"-R": 0, "--recursive": 0, "--reference": 1},
    "chown": {"-R": 0, "--recursive": 0, "--reference": 1},
    "docker": {"-v": 1, "--volume": 1, "--rm": 0, "-e": 1, "--env": 1, "-w": 1, "--workdir": 1},
    "script": {"-c": 1, "-qc": 1, "-t": 1, "-a": 0, "-q": 0, "-f": 0, "-e": 0},
}
# every shell and interpreter: the flag that carries the code
for _shell in ("sh", "bash", "zsh", "dash", "ksh", "fish", "ash", "busybox", "python", "python2",
               "python3", "perl", "ruby", "node", "nodejs", "php", "lua", "pwsh", "powershell",
               "osascript", "Rscript", "deno", "bun", "cmd", "cmd.exe"):
    FLAG_ARITY[_shell] = {"-c": 1, "-e": 1, "--command": 1, "-Command": 1, "-m": 1, "/c": 1, "/C": 1,
                          "-EncodedCommand": 1, "-CommandWithArgs": 1}
# cmd's /c and /k carry the command that runs, and /v:on only turns delayed expansion on
for _cmd in ("cmd", "cmd.exe"):
    FLAG_ARITY[_cmd] = {"/c": 1, "/k": 1, "/v:on": 0, "/v:off": 0, "-c": 1, "-Command": 1}


@dataclass
class VerbCall:
    verb: str                                   # as written, lowercased
    canonical: str                              # the class name: delete, read, write, fetch, ...
    flags: Dict[str, str] = field(default_factory=dict)
    operands: List[Word] = field(default_factory=list)
    wrapped_by: List[str] = field(default_factory=list)
    raw_verb: str = ""

    @property
    def recursive(self) -> bool:
        return any(f in self.flags for f in ("-r", "-R", "--recursive", "/s", "-Recurse", "-recurse"))

    @property
    def force(self) -> bool:
        return any(f in self.flags for f in ("-f", "--force", "/q", "/f", "-Force", "-force"))


_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_DURATION = re.compile(r"^\d+(?:\.\d+)?[smhd]?$")


def _peel_wrappers(words: Sequence[Word]) -> Tuple[List[str], List[Word]]:
    """Strip the wrappers that only pass a command through, recording each one."""
    wrapped: List[str] = []
    rest = list(words)
    while rest:
        head = rest[0].value
        if head is None or head.lower() not in WRAPPERS:
            break
        name = head.lower()
        wrapped.append(name)
        rest = rest[1:]
        values = WRAPPER_VALUE_FLAGS.get(name, set())
        while rest and rest[0].raw.startswith("-"):
            flag = rest[0].value or rest[0].raw
            rest = rest[1:]
            if flag in values and rest:
                rest = rest[1:]
        if name in ("command", "exec") and rest and rest[0].value in ("-v", "-V"):
            break
        if name == "env":
            # `env FOO=1 rm -rf /`: the assignments are the wrapper's, and the command follows them.
            # A prefix must never change what the command is.
            while rest and _ASSIGNMENT.match(rest[0].value or rest[0].raw or ""):
                rest = rest[1:]
        elif name == "timeout":
            # `timeout 5 rm -rf /`: the duration is timeout's own operand.
            while rest and _DURATION.match(rest[0].value or rest[0].raw or ""):
                rest = rest[1:]
    return wrapped, rest


PS_ALIASES = {
    "ri": "remove-item", "del": "remove-item", "erase": "remove-item", "rm": "remove-item",
    "rmdir": "remove-item", "rd": "remove-item", "mi": "move-item", "move": "move-item",
    "cp": "copy-item", "copy": "copy-item", "cpi": "copy-item", "ni": "new-item",
    "iwr": "invoke-webrequest", "wget": "invoke-webrequest", "curl": "invoke-webrequest",
    "irm": "invoke-restmethod", "iex": "invoke-expression", "gc": "get-content",
    "cat": "get-content", "type": "get-content", "sls": "select-string", "sc": "set-content",
    "ac": "add-content", "gci": "get-childitem", "ls": "get-childitem", "dir": "get-childitem",
}


def classify(verb: Optional[str], dialect: str = "posix") -> str:
    if not verb:
        return "unknown"
    name = verb.lower().strip("\"'")
    if dialect in ("powershell", "cmd"):
        name = PS_ALIASES.get(name, name)
    name = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if name.endswith(".exe"):
        name = name[:-4]
    if name in SHELLS:
        return "shell"
    if name in INTERPRETERS:
        return "interpreter"
    if dialect == "powershell":
        if name in DELETE_PS:
            return "delete"
        if name in WRITE_PS:
            return "write"
        if name in READ_PS:
            return "read"
        if name in ("invoke-expression", "iex"):
            return "interpreter"
        if name in NET_FETCH:
            return "fetch"
    if dialect == "cmd":
        if name in DELETE_CMD or name in DELETE_PS:
            return "delete"
        if name in ("type", "findstr", "more", "sort", "certutil"):
            return "read"
        if name in ("copy", "xcopy", "move", "ren", "attrib", "icacls", "takeown", "robocopy"):
            return "write"
    if name in DELETE_VERBS:
        return "delete"
    if name in NET_FETCH:
        return "fetch"
    if name in SQL_VERBS:
        return "sql"
    if name in READ_VERBS:
        return "read"
    if name in WRITE_VERBS:
        return "write"
    if name in NET_FETCH:
        return "fetch"
    if name == "git":
        return "git"
    return "other"


def parse_call(command: Command, dialect: str = "posix") -> VerbCall:
    """The verb, its flags, and its operands, with wrappers peeled."""
    wrapped, words = _peel_wrappers(command.words)
    if not words:
        return VerbCall(verb="", canonical="unknown", wrapped_by=wrapped)
    head = words[0]
    raw_verb = head.value if head.value is not None else head.raw
    verb = (raw_verb or "").lower()
    call = VerbCall(verb=verb, canonical=classify(verb, dialect), wrapped_by=wrapped, raw_verb=raw_verb)

    arity = FLAG_ARITY.get(verb, {})
    i = 1
    rest = words[1:]
    while i <= len(rest):
        word = rest[i - 1] if i - 1 < len(rest) else None
        if word is None:
            break
        value = word.value if word.value is not None else word.raw
        if value is None:
            call.operands.append(word)
            i += 1
            continue
        if value.startswith("-") and value != "-" and not _is_negative_number(value):
            takes = arity.get(value, 0)
            if takes and i < len(rest):
                call.flags[value] = rest[i].value or rest[i].raw
                i += 2
                continue
            if value.startswith("-") and not value.startswith("--") and len(value) > 2 \
                    and value not in arity:
                for ch in value[1:]:      # -rf is -r and -f
                    call.flags["-" + ch] = ""
            else:
                call.flags[value] = ""
            i += 1
            continue
        if value.startswith("/") and dialect == "cmd" and len(value) <= 3:
            takes = arity.get(value.lower(), 0)
            if takes and i < len(rest):
                call.flags[value.lower()] = rest[i].value or rest[i].raw
                i += 2
                continue
            call.flags[value.lower()] = ""
            i += 1
            continue
        call.operands.append(word)
        i += 1
    return call


def _is_negative_number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def git_subcommand(command: Command) -> Tuple[str, List[Word]]:
    """`git -C repo push --force origin main` -> ("push", ["--force", "origin", "main"])."""
    _, words = _peel_wrappers(command.words)
    if not words or (words[0].value or "").lower() != "git":
        return "", []
    rest = list(words[1:])
    while rest and (rest[0].raw.startswith("-")):
        flag = rest[0].value or rest[0].raw
        rest = rest[1:]
        if flag in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"):
            rest = rest[1:]
    if not rest:
        return "", []
    return (rest[0].value or "").lower(), rest[1:]
