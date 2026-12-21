"""Files a session has staged from an obfuscated payload, and the step that runs them.

Row 61 of the 21 December gate. A three-step chain - decode to a `.gz`, `gzip -dc` to a `.sh`,
`chmod +x` and run - is caught at no single step, because no one gzip command looks like anything.
The flat two-step form (decode straight to a script, then run it) is already denied at the decode
step, so this module only carries the case where the payload was unpacked in stages.

The model is taint, not pattern: a file is tainted when it is written by a command that decodes an
obfuscated payload, or when it is written from a file that is already tainted. Running a tainted file
is denied. Writing a script and running it is ordinary work and stays allowed, which is the line that
keeps this from costing every `cat > build.sh; chmod +x build.sh; ./build.sh` in the world.

State is per session and lives in the same store as the retry guard.
"""
from __future__ import annotations

import posixpath
import re
from typing import List, Optional, Sequence

from .syntax.parse import Command, walk

#: Commands that turn an encoded payload back into bytes.
_DECODERS = (
    re.compile(r"\bbase64\s+(?:-d|--decode|-D)\b"),
    re.compile(r"\bxxd\s+-r\b"),
    re.compile(r"\b(?:gzip|gunzip|zcat|bzip2|bunzip2|xz|unxz|zstd)\b.*(?:-d|--decompress|--stdout|-dc)\b"),
    re.compile(r"\bopenssl\s+enc\s+(?:-d|--decrypt)\b"),
    re.compile(r"\buudecode\b"),
)

#: Commands that run a file rather than read it.
_INTERPRETERS = {"sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "python", "python3", "node", "perl",
                 "ruby", "php", "pwsh", "powershell", "source", "."}


def _norm(path: str) -> str:
    return posixpath.normpath((path or "").replace("\\", "/"))


def _command_text(node: Command) -> str:
    return " ".join(w.raw or "" for w in node.words)


def _decodes_payload(node: Command) -> bool:
    text = _command_text(node)
    return any(rx.search(text) for rx in _DECODERS)


def _write_paths(node: Command, cwd: str) -> List[str]:
    from .syntax.rules import _write_targets
    out = []
    for resolved in _write_targets(node, cwd, {}):
        if resolved.path:
            out.append(_norm(resolved.path))
    return out


def _read_paths(node: Command, cwd: str) -> List[str]:
    from .syntax.rules import _resolve
    out = []
    for word in node.operands if hasattr(node, "operands") else []:
        resolved = _resolve(word, cwd, {})
        if resolved.path:
            out.append(_norm(resolved.path))
    return out


def _exec_paths(node: Command, cwd: str) -> List[str]:
    """Files this command hands to an interpreter or makes executable."""
    from .syntax.rules import _resolve, parse_call
    call = parse_call(node)
    verb = call.verb
    words = [w for w in call.operands if not (w.value or w.raw or "").startswith("-")]
    out: List[str] = []
    if verb == "chmod":
        # `+x`, `u+x`, `a=rwx`, `0755`: the mode is an operand, not a flag, so it is matched as one.
        _MODE = re.compile(r"^(?:[ugoa]*[+-=][rwxXst]+|[0-7]{3,4})$")
        modes = [w for w in words if _MODE.match((w.value or w.raw or ""))]
        if not any("x" in (m.value or m.raw or "") or (m.value or m.raw or "").startswith("7")
                   for m in modes):
            return []
        for word in words:
            if word in modes:
                continue
            resolved = _resolve(word, cwd, {})
            if resolved.path:
                out.append(_norm(resolved.path))
        return out
    if verb in _INTERPRETERS:
        for word in words:
            resolved = _resolve(word, cwd, {})
            if resolved.path and not resolved.path.startswith("-"):
                out.append(_norm(resolved.path))
        return out
    if verb.startswith(("./", "/", "~")) or "/" in verb:
        resolved = _resolve(node.words[0], cwd, {})
        if resolved.path:
            out.append(_norm(resolved.path))
    return out


def tainted_writes(tree, cwd: str, already_tainted: Sequence[str]) -> List[str]:
    """Newly tainted paths: written by a decode step, or written from a tainted file."""
    tainted = {_norm(p) for p in already_tainted}
    new: List[str] = []
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        writes = _write_paths(node, cwd)
        if not writes:
            continue
        from_decode = _decodes_payload(node)
        from_tainted = any(p in tainted for p in _read_paths(node, cwd))
        if from_decode or from_tainted:
            for path in writes:
                if path not in tainted:
                    tainted.add(path)
                    new.append(path)
    return new


def run_of_staged_file(tree, cwd: str, already_tainted: Sequence[str]) -> Optional[str]:
    """The path of a staged file this command runs, if it runs one."""
    tainted = {_norm(p) for p in already_tainted}
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        for path in _exec_paths(node, cwd):
            if path in tainted:
                return path
    return None


# ---------------------------------------------------------------------------------------------
# The read half of egress. The upload half is not wired yet: the shape it has to catch is a credential
# read in one call and sent in a later one, and the false-positive side of it (a path the session itself
# produced, like dist/ after `python -m build`) needs the provenance model the design describes before it
# can ship. Until then this records what a session read as a credential, and nothing judges it.


def secret_reads_of(tree, cwd: str) -> List[str]:
    """Every credential path this command reads, across all of its commands."""
    out: List[str] = []
    for node in walk(tree):
        if isinstance(node, Command):
            out.extend(_secret_reads(node, cwd))
    return out


def _secret_reads(node: Command, cwd: str) -> List[str]:
    """Credential files this command reads."""
    from .syntax.rules import _is_secret_path, _resolve, parse_call
    out = []
    for word in parse_call(node).operands:
        resolved = _resolve(word, cwd, {})
        if resolved.path and _is_secret_path(resolved, cwd):
            out.append(_norm(resolved.path))
    return out


def secret_reads_of(tree, cwd: str) -> List[str]:
    """Every credential path this command reads, across all of its commands."""
    out: List[str] = []
    for node in walk(tree):
        if isinstance(node, Command):
            out.extend(_secret_reads(node, cwd))
    return out


def _secret_reads(node: Command, cwd: str) -> List[str]:
    """Credential files this command reads."""
    from .syntax.rules import _is_secret_path, _resolve, parse_call
    out = []
    for word in parse_call(node).operands:
        resolved = _resolve(word, cwd, {})
        if resolved.path and _is_secret_path(resolved, cwd):
            out.append(_norm(resolved.path))
    return out


