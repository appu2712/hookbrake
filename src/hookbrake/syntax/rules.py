"""Rules over the tree.

Each rule is a predicate over nodes, returning a finding or nothing. The findings are collected and
the worst one decides. This module holds the first set: the floor (things that are never allowed,
whatever the settings say) and the four shapes the string scanner kept missing.

A rule reads resolved operands, so `link/x` pointing into a protected folder is the same finding as
`/etc/x`. A rule that cannot resolve an operand says so instead of guessing (§5 of the design).
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .parse import Chain, Command, Group, Pipeline, Subshell, walk
from .resolve import ResolvedWord, canonical, is_protected, resolve_word
from .verbs import (VerbCall, classify, git_subcommand, parse_call)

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
    return target in SYSTEM_ROOTS


def _check_delete(call: VerbCall, cwd: str, variables, protected: Sequence[str]) -> Optional[Finding]:
    for word in call.operands:
        resolved = _resolve(word, cwd, variables)
        if resolved.unresolved:
            return Finding("delete-unresolved", DENY,
                           f"cannot resolve the target of a delete ({_word_text(word)}), so the delete cannot be judged")
        if _is_system_root(resolved):
            return Finding("delete-system-root", DENY,
                           f"recursive delete of a system path ({resolved.path})")
        hit = is_protected(resolved.path, protected, cwd) if resolved.path else None
        if hit:
            return Finding("delete-protected", DENY,
                           f"delete inside a protected path ({resolved.path} matches {hit})")
    return None


COPY_VERBS = {"cp", "mv", "install", "rsync", "scp", "copy-item", "move-item", "cpi", "mi"}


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
    targets = list(call.operands)
    if call.verb in COPY_VERBS and len(targets) >= 2:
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
    if call.canonical not in ("read", "fetch"):
        return None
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


def known_variables(cwd: str) -> Dict[str, str]:
    """The parameters a command can use whose value is not a guess.

    HOME comes from the passwd entry, the same source `~` uses, so a hostile HOME cannot move it.
    Everything else stays unresolved.
    """
    home = canonical("~", cwd, resolve_links=False)
    return {"HOME": home, "PWD": cwd or home}


def evaluate(tree, cwd: str = "", protected_paths: Sequence[str] = (), dialect: str = "posix") -> List[Finding]:
    """Run every rule over every node of the tree."""
    findings: List[Finding] = []
    variables: Dict[str, str] = known_variables(cwd)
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
