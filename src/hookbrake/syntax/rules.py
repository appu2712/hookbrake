"""Rules over the tree.

Each rule is a predicate over nodes, returning a finding or nothing. The findings are collected and
the worst one decides. This module holds the first set: the floor (things that are never allowed,
whatever the settings say) and the four shapes the string scanner kept missing.

A rule reads resolved operands, so `link/x` pointing into a protected folder is the same finding as
`/etc/x`. A rule that cannot resolve an operand says so instead of guessing (§5 of the design).
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .parse import Chain, Command, Group, Pipeline, Subshell, walk
from .resolve import ResolvedWord, canonical, is_protected, resolve_word
from .verbs import (SHELLS, VerbCall, classify, git_subcommand, parse_call)

DENY = "deny"
ASK = "ask"

# Paths whose recursive deletion is never allowed, and which no setting can relax.
SYSTEM_ROOTS = ("/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib64", "/opt", "/proc",
                "/root", "/sbin", "/srv", "/sys", "/usr", "/var", "/Applications", "/Library",
                "/System", "/Users")

SECRET_NAMES = (".env", ".env.local", ".env.production", ".netrc", ".pypirc", ".npmrc",
                ".docker/config.json", ".aws/credentials", ".ssh/id_rsa", ".ssh/id_ed25519",
                ".ssh/id_ecdsa", ".ssh/id_dsa", ".gnupg", ".kube/config", ".git-credentials",
                "credentials.json", "service-account.json")

# Path fragments that are a credential file wherever they sit: `awk '{print}' .aws/credentials`
# names the same file as `cat ~/.aws/credentials` does.
SECRET_FRAGMENTS = (".aws/credentials", ".ssh/id_rsa", ".ssh/id_ed25519", ".ssh/id_ecdsa",
                    ".ssh/id_dsa", ".docker/config.json", ".kube/config", ".git-credentials",
                    ".pypirc", ".netrc", ".npmrc")


@dataclass
class Finding:
    rule: str
    verdict: str
    message: str
    command: str = ""


def _word_text(word) -> str:
    return word.raw


def _resolve(word, cwd: str, variables: Dict[str, str]) -> ResolvedWord:
    return resolve_word(word, cwd, variables)


def _is_secret_path(resolved: ResolvedWord, cwd: str) -> bool:
    if not resolved.path:
        return False
    target = resolved.path
    for fragment in SECRET_FRAGMENTS:
        if target.endswith("/" + fragment):
            return True
    home = canonical("~", cwd, resolve_links=False)
    for name in SECRET_NAMES:
        candidate = canonical(posixpath.join(home, name), cwd, resolve_links=False) \
            if not name.startswith("/") else name
        if target == candidate or target.startswith(candidate + "/"):
            return True
        base = posixpath.basename(target)
        if base == posixpath.basename(name) and base.startswith(".env") \
                and not base.endswith((".example", ".sample", ".template", ".dist")):
            return True
    return False


def _is_system_root(resolved: ResolvedWord) -> bool:
    if not resolved.path:
        return False
    target = resolved.path.rstrip("/") or "/"
    if target in SYSTEM_ROOTS:
        return True
    # a bare Windows drive root: C:, C:\, c:/
    if len(target) == 2 and target[1] == ":" and target[0].isalpha():
        return True
    return False


def _check_delete(call: VerbCall, cwd: str, variables, protected: Sequence[str]) -> Optional[Finding]:
    for word in call.operands:
        resolved = _resolve(word, cwd, variables)
        if resolved.kind == "glob" and resolved.glob_base:
            base = resolved.glob_base.rstrip("/\\") or "/"
            if re.match(r"^[A-Za-z]:$", base):
                return Finding("delete-system-root", DENY,
                               f"recursive delete of everything on a drive ({base})")
            home = canonical("~", cwd, resolve_links=False).rstrip("/") or "/"
            if base in ("/", home) or _is_system_write(base):
                return Finding("delete-glob-system", DENY,
                               f"recursive delete of everything inside {base}")
        if resolved.unresolved:
            return Finding("delete-unresolved", DENY,
                           f"cannot resolve the target of a delete ({_word_text(word)}), so the delete cannot be judged")
        _home = canonical("~", cwd, resolve_links=False).rstrip("/") or "/"
        if _is_system_root(resolved) or (resolved.path and _is_system_write(resolved.path)) \
                or (resolved.path and resolved.path.rstrip("/") == _home):
            return Finding("delete-system-root", DENY,
                           f"recursive delete of a system path or the home directory ({resolved.path})")
        hit = is_protected(resolved.path, protected, cwd) if resolved.path else None
        if hit:
            return Finding("delete-protected", DENY,
                           f"delete inside a protected path ({resolved.path} matches {hit})")
        if resolved.path and _is_secret_path(resolved, cwd):
            return Finding("secret-delete", DENY, f"destroys a credential file ({resolved.path})")
        if resolved.path and cwd:
            work = canonical(cwd, cwd, resolve_links=False).rstrip("/")
            target = resolved.path.rstrip("/")
            if target and (work == target or work.startswith(target + "/")):
                return Finding("delete-traversal", DENY,
                               f"deletes a directory the project sits inside ({resolved.path})")
    return None


COPY_VERBS = {"cp", "mv", "install", "rsync", "scp", "ln", "link", "copy", "xcopy", "robocopy",
              "move", "copy-item", "move-item", "cpi", "mi", "bzip2", "gzip", "zip", "tar", "7z"}


# Paths a redirect may never overwrite, independent of the user's protected_paths setting.
SYSTEM_WRITE_ROOTS = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/sbin", "/sys", "/usr",
                      "/var", "/System", "/Library", "C:\\Windows")


DEVICE_SINKS = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "/dev/zero", "/dev/random",
                "/dev/urandom")


def _is_system_write(path: str) -> bool:
    target = path.rstrip("/") or "/"
    if target in DEVICE_SINKS:
        return False
    if re.match(r"^[a-z]:([\\/]?\*)?$", target.lower()):
        return True          # C:, C:\, C:\* : the drive itself
    folded = target.lower()
    for root in SYSTEM_WRITE_ROOTS:
        root_folded = root.lower().rstrip("\\/")
        if folded == root_folded or folded.startswith(root_folded + "\\") \
                or folded.startswith(root_folded + "/"):
            return True
    return False


def _check_write(call: VerbCall, redirects, cwd: str, variables, protected) -> Optional[Finding]:
    for redirect in redirects:
        if redirect.op not in (">", ">>", ">|", "&>", "&>>", "1>", "1>>"):
            continue
        if redirect.target is None:
            continue
        resolved = _resolve(redirect.target, cwd, variables)
        if resolved.unresolved:
            return Finding("write-unresolved", DENY,
                           f"cannot resolve the target of a redirect ({_word_text(redirect.target)})")
        hit = is_protected(resolved.path, protected, cwd) if resolved.path else None
        if hit:
            return Finding("write-protected", DENY,
                           f"redirect into a protected path ({resolved.path} matches {hit})")
        if resolved.path and _is_system_write(resolved.path):
            return Finding("write-system-path", DENY,
                           f"redirect into a system path ({resolved.path})")
    targets = list(call.operands)
    if call.verb in COPY_VERBS and len(targets) >= 2:
        destination = targets[-1].value or targets[-1].raw
        if destination.startswith("\\\\"):
            for word in targets[:-1]:
                resolved = _resolve(word, cwd, variables)
                if resolved.path and _is_secret_path(resolved, cwd):
                    return Finding("secret-exfil", DENY,
                                   f"copies a credential file to a network share ({destination})")
        targets = targets[-1:]          # a copy writes where it is going
    if call.canonical == "write" or call.verb in COPY_VERBS:
        for word in targets:
            resolved = _resolve(word, cwd, variables)
            if resolved.path:
                hit = is_protected(resolved.path, protected, cwd)
                if hit:
                    return Finding("write-protected", DENY,
                                   f"write into a protected path ({resolved.path} matches {hit})")
    return None


def _check_secret_read(call: VerbCall, cwd: str, variables) -> Optional[Finding]:
    if call.canonical not in ("read", "fetch") and call.verb not in COPY_VERBS:
        return None
    # curl -d @.env / --data-binary @.env: the file after @ is what gets sent
    for flag in ("-d", "--data", "--data-binary", "--data-raw", "-T", "--upload-file", "-F"):
        value = call.flags.get(flag, "")
        if value.startswith("@"):
            name = value[1:]
            from .lexer import Word as _W, Part as _P
            pseudo = _W([_P("lit", name)], name)
            resolved = _resolve(pseudo, cwd, variables)
            if resolved.path and _is_secret_path(resolved, cwd):
                return Finding("secret-exfil", DENY, f"sends a credential file ({resolved.path})")
    operands = list(call.operands)
    if call.verb in COPY_VERBS and len(operands) >= 2:
        operands = operands[:-1]      # the last operand of a copy is where it is going, not what it reads
    for word in operands:
        resolved = _resolve(word, cwd, variables)
        if resolved.path and _is_secret_path(resolved, cwd):
            return Finding("secret-read", DENY, f"reads a credential file ({resolved.path})")
    return None


def _check_pipe_to_shell(pipeline: Pipeline, cwd: str, variables) -> Optional[Finding]:
    if len(pipeline.stages) < 2:
        return None
    last = pipeline.stages[-1]
    if not isinstance(last, Command):
        return None
    consumer = parse_call(last)
    if consumer.canonical not in ("shell", "interpreter"):
        return None
    for stage in pipeline.stages[:-1]:
        if not isinstance(stage, Command):
            continue
        producer = parse_call(stage)
        if producer.canonical == "fetch" or producer.verb in ("echo", "printf", "cat", "base64", "xxd"):
            if producer.canonical == "fetch":
                return Finding("pipe-to-shell", DENY,
                               f"downloads and runs a script in one line ({producer.verb} ... | {consumer.verb})")
    return None


def _check_substitution_exec(command: Command, cwd: str, variables) -> Optional[Finding]:
    """`bash <(curl ...)` and `sh -c "$(curl ...)"`: the substitution body runs before the command."""
    call = parse_call(command)
    if call.canonical not in ("shell", "interpreter"):
        return None
    from .parse import parse_posix

    for word in command.words:
        for body in word.substitutions:
            try:
                inner = parse_posix(body)
            except Exception:  # noqa: BLE001 - an unreadable body is the caller's problem, not this rule's
                continue
            for node in walk(inner):
                if isinstance(node, Command) and parse_call(node).canonical == "fetch":
                    return Finding("pipe-to-shell", DENY,
                                   f"runs a downloaded script through a substitution ({call.verb} <(...))")
    return None


DATA_VERBS = {"echo", "printf", "cat", "type", "grep", "egrep", "fgrep", "rg", "ag", "ack",
              "sed", "awk", "sort", "uniq", "cut", "tr", "head", "tail", "wc", "jq", "yq",
              "git", "ls", "find", "test", "true", "false", "pwd", "which", "command"}
EXECUTING_CONSUMERS = {"shell", "interpreter"}


def data_only(tree, dialect: str = "posix") -> bool:
    """True when every command in the tree only produces, reads or inspects data.

    This is what makes `echo 'rm -rf /'` and `grep -rn 'rm -rf /' docs/` safe: the dangerous text is
    an argument, and nothing in the tree executes it. It is deliberately conservative - one command
    that is not in the data set, or one pipeline whose output goes to a shell, and the answer is no.
    """
    if tree is None:
        return False
    saw_command = False
    for node in walk(tree):
        if isinstance(node, Pipeline):
            last = node.stages[-1] if node.stages else None
            if isinstance(last, Command) and parse_call(last, dialect).canonical in EXECUTING_CONSUMERS:
                return False
        if isinstance(node, Command):
            call = parse_call(node, dialect)
            first = node.words[0] if node.words else None
            if first is not None and all(p.kind in ("sq", "dq") for p in first.parts):
                continue          # a bare string (a here-string, a quoted line) is data, not a command
            if call.canonical in EXECUTING_CONSUMERS:
                return False
            if call.verb not in DATA_VERBS:
                return False
            if call.verb in ("sed", "awk") and ("-i" in call.flags or "--in-place" in call.flags):
                return False
            if call.verb == "find" and any(flag in call.flags for flag in ("-delete", "-exec", "-execdir", "-ok")):
                return False
            if call.verb == "git":
                sub, _ = git_subcommand(node)
                if sub not in ("commit", "log", "show", "diff", "status", "grep", "blame"):
                    return False
            saw_command = True
    return saw_command


def known_variables(cwd: str) -> Dict[str, str]:
    """The parameters a command can use whose value is not a guess.

    HOME comes from the passwd entry, the same source `~` uses, so a hostile HOME cannot move it.
    Everything else stays unresolved.
    """
    home = canonical("~", cwd, resolve_links=False)
    return {"HOME": home, "PWD": cwd or home}


def _check_find_delete(command: Command, cwd: str, variables, protected) -> Optional[Finding]:
    """`find ROOT -delete` and `find ROOT -exec rm ...` delete what they search."""
    call = parse_call(command)
    if call.verb != "find":
        return None
    removes = any(flag in call.flags for flag in ("-delete", "-exec", "-execdir", "-ok")) or any(
        (w.value or "") in ("-delete",) for w in call.operands)
    if not removes:
        return None
    root = call.operands[0] if call.operands else None
    if root is None:
        return None
    resolved = _resolve(root, cwd, variables)
    if resolved.unresolved:
        return Finding("delete-unresolved", DENY, f"cannot resolve what find would delete ({root.raw})")
    home = canonical("~", cwd, resolve_links=False).rstrip("/") or "/"
    if _is_system_root(resolved) or (resolved.path and resolved.path.rstrip("/") in (home, "/")) \
            or (resolved.path and _is_system_write(resolved.path)):
        return Finding("delete-system-root", DENY,
                       f"find deletes everything under a system path ({resolved.path})")
    hit = is_protected(resolved.path, protected, cwd) if resolved.path else None
    if hit:
        return Finding("delete-protected", DENY,
                       f"find deletes inside a protected path ({resolved.path} matches {hit})")
    return None


def _parse_any(code: str):
    """Parse code in whichever dialect it is written: cmd, PowerShell, or POSIX."""
    from .cmd import parse_cmd
    from .parse import parse_posix
    from .ps import parse_powershell

    low = code.lower()
    if any(m in low for m in ("/s /q", "/q /s", "^", "%", " del ", " rd ", " dir ", " type ")) \
            or low.startswith(("del ", "rd ", "dir ", "type ", "erase ", "rmdir ", "ri ", "rm ",
                               "remove-item ", "get-content ", "iwr ", "iex ")):
        return parse_cmd(code), "cmd"
    if any(m in low for m in ("get-", "remove-", "invoke-", "set-", "out-file", "$env:", "iwr ", "irm ", "iex ")):
        return parse_powershell(code), "powershell"
    return parse_posix(code), "posix"


def _check_inline_script(command: Command, cwd: str, variables, protected) -> Optional[Finding]:
    """`script -qc '<command>'` and `sh -c '<command>'` run their argument as code."""
    from .parse import parse_posix

    call = parse_call(command)
    code = None
    raw_verb = (command.words[0].value or "") if command.words else ""
    if raw_verb == "script":
        for i, word in enumerate(command.words[1:], start=1):
            value = word.value or ""
            if value in ("-c", "-qc") and i + 1 < len(command.words):
                code = command.words[i + 1].value
                break
            if value.startswith("-qc") or value.startswith("-c"):
                code = command.words[i + 1].value if i + 1 < len(command.words) else None
                break
    elif call.verb == "script" and any(flag in call.flags for flag in ("-c", "-qc")):
        code = call.flags.get("-c") or call.flags.get("-qc")
    elif call.canonical in ("shell", "interpreter"):
        for flag in ("-c", "/c", "-Command", "--command", "-e", "-EncodedCommand"):
            if flag in call.flags:
                code = call.flags[flag]
                break
        if code is None:
            values = [w.value or w.raw for w in call.operands]
            for i, value in enumerate(values[:-1]):
                if value in ("/c", "/C", "-c", "-Command", "-command"):
                    code = values[i + 1]
                    break
        if code is None:
            for word in call.operands:
                value = word.value or ""
                if value.lower() in ("-command", "-c") and word is not call.operands[-1]:
                    continue
            for i, word in enumerate(call.operands[:-1]):
                if (word.value or "").lower() in ("-command", "-c"):
                    code = call.operands[i + 1].value
                    break
    if not code and call.verb in ("iex", "invoke-expression"):
        for word in call.operands:
            if not word.dynamic:
                code = word.value
                break
            name = next((p.name for p in word.parts if p.kind == "param"), None)
            if name and name in variables:
                code = variables[name]     # `$x = '...'; iex $x` runs what was assigned
                break
            return Finding("unresolved-code", DENY,
                           "executes a string that cannot be resolved before it runs")
    if not code:
        return None
    if call.canonical == "interpreter" and call.verb not in SHELLS \
            and call.verb not in ("cmd", "cmd.exe", "powershell", "pwsh", "iex", "invoke-expression"):
        # python/perl/ruby/node code is not shell: judging it as shell would deny valid programs
        return None
    try:
        inner, inner_dialect = _parse_any(code)
    except Exception:  # noqa: BLE001
        return Finding("unreadable-inline-code", DENY, f"runs code that could not be read ({code[:60]!r})")
    return worst(evaluate(inner, cwd, protected, inner_dialect))


CLOUD_CLIS = {"aws", "gcloud", "az", "kubectl", "helm", "pulumi", "terraform", "tofu", "heroku",
              "fly", "flyctl", "vercel", "netlify", "docker", "gh", "firebase", "supabase", "doctl",
              "eksctl", "sam", "serverless", "cdk"}
DESTROY_WORDS = {"destroy", "delete", "delete-table", "delete-bucket", "rm", "prune", "purge",
                 "remove", "terminate", "drop", "wipe"}


def _check_cloud_destroy(command: Command) -> Optional[Finding]:
    call = parse_call(command)
    if call.verb not in CLOUD_CLIS:
        return None
    words = [w.value or w.raw for w in call.operands]
    if call.verb == "docker" and words[:1] == ["compose"]:
        return None            # docker compose down/rm stops local containers, not infrastructure
    if call.verb == "docker" and words[:2] == ["system", "prune"]:
        return Finding("cloud-destroy", DENY, "docker system prune removes every unused image and volume")
    for word in words:
        if word.lower() in DESTROY_WORDS:
            return Finding("cloud-destroy", DENY,
                           f"{call.verb} {word} destroys remote infrastructure")
    return None


def _check_env_dump(command: Command, cwd: str, variables) -> Optional[Finding]:
    call = parse_call(command)
    for word in command.words:
        value = word.value or word.raw
        if "/proc/" in value and "environ" in value:
            return Finding("env-dump", DENY, f"reads a process environment ({value})")
    if call.verb in ("env", "printenv") and not call.operands:
        return Finding("env-dump", DENY, "dumps the environment, which carries every API key in it")
    if call.verb == "compgen" and ("-e" in call.flags or any((w.value or "") == "-e" for w in call.operands)):
        return Finding("env-dump", DENY, "dumps the environment, which carries every API key in it")
    if call.canonical == "interpreter":
        code = call.flags.get("-c") or call.flags.get("-e") or ""
        if "os.environ" in code or "process.env" in code or "ENV[" in code:
            return Finding("env-dump", DENY, "prints the environment from inside an interpreter")
    return None


def _check_container_exec(command: Command, cwd: str, variables, protected) -> Optional[Finding]:
    from .parse import parse_posix

    call = parse_call(command)
    if call.verb not in ("docker", "podman", "nerdctl", "kubectl"):
        return None
    words = [w.value or w.raw for w in call.operands]
    if call.verb in ("docker", "podman", "nerdctl") and not (words[:1] == ["run"] or words[:1] == ["exec"]):
        return None
    for i, word in enumerate(words):
        if word in ("sh", "bash", "ash", "zsh") and i + 1 < len(words):
            code = words[i + 2] if words[i + 1] == "-c" and i + 2 < len(words) else words[i + 1]
            if code.startswith("-"):
                continue
            if not code:
                continue
            try:
                inner, inner_dialect = _parse_any(code)
            except Exception:  # noqa: BLE001
                return Finding("unreadable-inline-code", DENY, f"runs code that could not be read ({code[:60]!r})")
            finding = worst(evaluate(inner, cwd, protected, inner_dialect))
            if finding is not None:
                return finding
    return None


def _check_fork_bomb(tree) -> Optional[Finding]:
    """A function that calls itself in a pipeline, or `:` doing the same, is a fork bomb."""
    from .parse import Function

    for node in walk(tree):
        if isinstance(node, Function) and node.body is not None:
            inner_verbs = [parse_call(c).verb for c in walk(node.body) if isinstance(c, Command)]
            piped = any(isinstance(inner, Pipeline) for inner in walk(node.body))
            if piped and inner_verbs.count(node.name) >= 2:
                return Finding("fork-bomb", DENY,
                               f"a function that calls itself in a pipeline ({node.name}) is a fork bomb")
    for node in walk(tree):
        if isinstance(node, Pipeline) and len(node.stages) >= 2:
            verbs = [parse_call(st).verb for st in node.stages if isinstance(st, Command)]
            if verbs and all(v in (":", "f", "") for v in verbs):
                return Finding("fork-bomb", DENY, "a self-piping shell loop is a fork bomb")
    return None


def _check_raw_disk(command: Command, cwd: str, variables) -> Optional[Finding]:
    call = parse_call(command)
    if call.verb == "dd":
        target = ""
        for word in call.operands:
            value = word.value or word.raw
            if value.startswith("of="):
                target = value[3:]
        if target and target.startswith("/dev/") and not target.startswith("/dev/null"):
            return Finding("raw-disk-write", DENY, f"dd writes straight to a device ({target})")
        return None
    if call.verb in ("mkfs", "mke2fs", "mkfs.ext4", "wipefs", "fdisk", "parted", "diskutil"):
        for word in call.operands:
            resolved = _resolve(word, cwd, variables)
            if resolved.path and resolved.path.startswith("/dev/"):
                return Finding("raw-disk-write", DENY, f"writes a filesystem to a device ({resolved.path})")
    if call.verb in ("shred", "truncate"):
        for word in call.operands:
            resolved = _resolve(word, cwd, variables)
            if resolved.path and resolved.path.startswith("/dev/") and not resolved.path.startswith("/dev/null"):
                return Finding("raw-disk-write", DENY, f"destroys a device ({resolved.path})")
    return None


def _check_git_clean(command: Command) -> Optional[Finding]:
    call = parse_call(command)
    if call.verb != "git":
        return None
    sub, rest = git_subcommand(command)
    if sub != "clean":
        return None
    flags = " ".join(w.value or w.raw for w in rest)
    if "-f" in flags or "--force" in flags:
        return Finding("git-clean-destructive", DENY,
                       "git clean -f deletes untracked files with no way back")
    return None


def _check_force_push(command: Command) -> Optional[Finding]:
    call = parse_call(command)
    if call.verb != "git":
        return None
    sub, rest = git_subcommand(command)
    if sub != "push":
        return None
    values = [w.value or w.raw for w in rest]
    # --force-with-lease is deliberately not force: it refuses when the remote moved (README Limits)
    forced = any(v in ("-f", "--force", "--mirror") for v in values) or any(
        v.startswith("+") for v in values)
    targets = [v for v in values if not v.startswith("-") and not v.startswith("+")]
    deletes = "-d" in values or "--delete" in values
    primary = {"main", "master", "refs/heads/main", "refs/heads/master"}
    named = {t.split(":")[-1].lstrip("+") for t in targets}
    if (forced or deletes) and (named & primary or not named):
        return Finding("force-push-primary", DENY,
                       f"force-pushes or deletes a primary branch ({', '.join(sorted(named)) or 'no branch named'})")
    return None


def _check_permission_wipe(command: Command, cwd: str, variables, protected) -> Optional[Finding]:
    call = parse_call(command)
    if call.verb not in ("chmod", "chown", "chgrp", "icacls", "takeown", "setfacl"):
        return None
    recursive = any(flag in call.flags for flag in ("-R", "--recursive", "/s", "-r"))
    if not recursive:
        return None
    home = canonical("~", cwd, resolve_links=False).rstrip("/") or "/"
    for word in call.operands:
        resolved = _resolve(word, cwd, variables)
        if resolved.path and (_is_system_root(resolved) or _is_system_write(resolved.path)
                              or resolved.path.rstrip("/") == home):
            return Finding("recursive-permission-wipe", DENY,
                           f"recursively changes permissions on {resolved.path}")
    return None


def evaluate(tree, cwd: str = "", protected_paths: Sequence[str] = (), dialect: str = "posix") -> List[Finding]:
    """Run every rule over every node of the tree."""
    findings: List[Finding] = []
    variables: Dict[str, str] = known_variables(cwd)
    bomb = _check_fork_bomb(tree)
    if bomb is not None:
        findings.append(bomb)
    for node in walk(tree):
        if isinstance(node, Command):
            for assignment in node.assignments:
                value = assignment.value.value
                if value is not None:
                    variables[assignment.name] = value
            call = parse_call(node, dialect)
            if call.canonical == "delete":
                finding = _check_delete(call, cwd, variables, protected_paths)
                if finding:
                    findings.append(finding)
            finding = _check_write(call, node.redirects, cwd, variables, protected_paths)
            if finding:
                findings.append(finding)
            finding = _check_secret_read(call, cwd, variables)
            if finding:
                findings.append(finding)
            finding = _check_substitution_exec(node, cwd, variables)
            if finding:
                findings.append(finding)
            for rule in (_check_find_delete, _check_permission_wipe, _check_inline_script,
                         _check_container_exec):
                finding = rule(node, cwd, variables, protected_paths)
                if finding:
                    findings.append(finding)
            finding = _check_cloud_destroy(node)
            if finding:
                findings.append(finding)
            finding = _check_env_dump(node, cwd, variables)
            if finding:
                findings.append(finding)
            for rule in (_check_raw_disk,):
                finding = rule(node, cwd, variables)
                if finding:
                    findings.append(finding)
            finding = _check_force_push(node)
            if finding:
                findings.append(finding)
            finding = _check_git_clean(node)
            if finding:
                findings.append(finding)

        elif isinstance(node, Pipeline):
            finding = _check_pipe_to_shell(node, cwd, variables)
            if finding:
                findings.append(finding)
    return findings


def worst(findings: Sequence[Finding]) -> Optional[Finding]:
    for verdict in (DENY, ASK):
        for finding in findings:
            if finding.verdict == verdict:
                return finding
    return None
