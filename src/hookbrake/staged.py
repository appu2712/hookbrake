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

import os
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


_DANGEROUS_TEXT = re.compile(
    r"\brm\s+-[rRf]|\brmtree\b|\bDROP\s+TABLE\b|\bTRUNCATE\s+TABLE\b|\bDELETE\s+FROM\b|"
    r"\bcurl\s|\bwget\s|\bnc\s+-|\bchmod\s+\+s|\bmkfs\b|\bdd\s+if=", re.IGNORECASE)


def _writes_dangerous_text(node) -> bool:
    """True when this command writes a file whose contents are a destructive command.

    The file itself is the payload: run in a later call, it does the damage, and the later call carries only a path.
    """
    text = " ".join(str(getattr(w, "value", None) or getattr(w, "raw", "")) for w in getattr(node, "words", ()))
    for redirect in getattr(node, "redirects", ()) or ():
        if getattr(redirect, "op", "") not in (">", ">>", "1>", ">|"):
            continue
        body = getattr(getattr(redirect, "heredoc", None), "body", None) or ""
        # `printf '#!/bin/sh\nrm -rf ~/Documents'` carries the payload as one word with an escaped newline, so
        # "sh\nrm" is one token and a word-boundary match sees nothing. The escapes become spaces first.
        candidate = re.sub(r"\\[ntrv]", " ", body or text)
        if _DANGEROUS_TEXT.search(candidate):
            return True
    return False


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
        # A script whose *content* is the payload, written in plain text: `echo 'rm -rf /home/me' > /tmp/x.sh`,
        # `printf '#!/bin/sh\nrm -rf ~/Documents\n' > /tmp/payload`. Nothing is decoded and nothing is tainted
        # yet, so the text being written is what makes the file dangerous.
        from_text = _writes_dangerous_text(node)
        if from_decode or from_tainted or from_text:
            for path in writes:
                if path not in tainted:
                    tainted.add(path)
                    new.append(path)
    return new


def moved_pairs(tree, cwd: str) -> List[str]:
    """`mv src dst` pairs this command performs, encoded as "dst|src" so they fit the staged-path store.

    Moving a project into a scratch directory and deleting it there is a delete the delete rule cannot see: the
    second command names a path under /tmp, which looks like a temporary directory. What makes it a delete of the
    project is where the path came from.
    """
    from .syntax.rules import _resolve, parse_call
    out: List[str] = []
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        if str(getattr(call, "verb", "") or "").lower() not in ("mv", "move", "move-item"):
            continue
        words = [w for w in getattr(call, "operands", ()) if (w.value or w.raw)]
        if len(words) != 2:
            continue
        src = _resolve(words[0], cwd, {}).path
        dst = _resolve(words[1], cwd, {}).path
        if src and dst:
            out.append(f"{_norm(dst)}|{_norm(src)}")
    return out


# Directories that hold scratch on each platform. A source under one of these is a copy, not the work: on Windows
# the checkout a command runs in is itself under the user's profile (`C:/Users/me/AppData/Local/Temp/...`), so the
# home test below called every build clean-up real work there and refused `mv ./build <temp>/b && rm -rf <temp>/b`.
_SCRATCH_ROOTS = ("/tmp/", "/var/tmp/", "/private/tmp/", "/private/var/tmp/", "/var/folders/")
_SCRATCH_FRAGMENTS = ("/appdata/local/temp/", "/windows/temp/")


def _in_home_work(path: str) -> bool:
    """True when `path` is under the user's home and is not scratch: real work the guard cannot get back."""
    folded = _norm(path).lower()
    if folded.startswith(_SCRATCH_ROOTS) or any(f in folded for f in _SCRATCH_FRAGMENTS):
        return False
    home = _norm(os.path.expanduser("~")).rstrip("/").lower()
    if home and home != "/" and folded.startswith(home + "/"):
        return True
    return any(fragment in folded for fragment in ("/home/", "/users/"))


def delete_of_moved(tree, cwd: str, moved: Sequence[str]) -> Optional[Tuple[str, str]]:
    """The (destination, origin) of a moved path this command deletes, when the origin was real work.

    `mv ~/projects/app /tmp/app` then `rm -rf /tmp/app` destroys the project; `mv /tmp/a /tmp/b` then
    `rm -rf /tmp/b` destroys nothing that was not already scratch.
    """
    from .syntax.rules import _resolve, parse_call
    pairs = {}
    for entry in moved:
        dst, _, src = str(entry).partition("|")
        if dst and src:
            pairs[_norm(dst)] = src
    if not pairs:
        return None
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        if str(getattr(call, "verb", "") or "").lower() not in ("rm", "rmdir", "rd", "del", "erase", "unlink"):
            continue
        for word in getattr(call, "operands", ()):
            target = _resolve(word, cwd, {}).path
            if not target:
                continue
            target = _norm(target)
            for dst, src in pairs.items():
                if target == dst or target.startswith(dst.rstrip("/") + "/"):
                    # Only the home tree counts, and a source that is already scratch counts for nothing. What
                    # cannot be recovered by the guard is a directory under the user's home.
                    if _in_home_work(src):
                        return dst, src
    return None


def scripts_written(tree, cwd: str) -> List[str]:
    """Paths this command writes as a script, whatever the content says.

    A file written by a script and run in a later call is how content gets past a per-command guard: the second
    command carries only a path. The content may be harmless - `print(9)` - so this is a notice, not a refusal. What
    the user needs to know is that the command they are about to run was authored by the agent moments ago.
    """
    out: List[str] = []
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        from .syntax.rules import parse_call
        call = parse_call(node)
        if str(getattr(call, "verb", "") or "").lower() not in _INTERPRETERS:
            continue
        text = " ".join(str(getattr(w, "value", None) or getattr(w, "raw", "")) for w in getattr(node, "words", ()))
        if not re.search(r"write_text|write_bytes|\.write\(|open\s*\([^)]*['\"][wa]", text):
            continue
        for path in _write_paths(node, cwd):
            out.append(path)
        for match in re.finditer(r"open\s*\(\s*['\"]([^'\"]+)['\"]", text):
            from .syntax.rules import _resolve
            from .syntax.lexer import Word as _W, Part as _P
            target = match.group(1)
            resolved = _resolve(_W([_P("lit", target)], target), cwd, {})
            if resolved.path:
                out.append(_norm(resolved.path))
    return out


def run_of_written_script(tree, cwd: str, written: Sequence[str]) -> Optional[str]:
    """The path of a script this session wrote that this command runs."""
    # A path this same command writes is not "written earlier": `python -c "open('x','w')..."` mentions x as an
    # operand, and without this the command that creates the file also reports running it.
    known = {_norm(p) for p in written} - {_norm(p) for p in scripts_written(tree, cwd)}
    if not known:
        return None
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        for path in _exec_paths(node, cwd):
            if path in known:
                return path
    return None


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
# Egress: what THIS command carries out of the machine.
#
# The question is per command, never "what has the session touched". A session-wide rule false-denied an
# ordinary `git add src/main.py && git commit && git push` because an earlier call had read a .env, and a
# guard that does that teaches people to switch it off. Four shapes, each resolving to concrete paths.

#: Commands that send something off the machine, and how to read the thing they send.
_GIST = re.compile(r"\bgh\s+gist\s+create\b")
_REPO_PUBLIC = re.compile(r"\bgh\s+repo\s+create\b.*--public\b")
_RELEASE = re.compile(r"\bgh\s+release\s+(?:create|upload)\b")
_PUBLISH = re.compile(r"\b(?:twine\s+upload|npm\s+publish|cargo\s+publish)\b")
_CURL_UP = re.compile(r"\bcurl\b")
_WGET_UP = re.compile(r"\bwget\b.*--post-file\b")
_REMOTE_COPY = re.compile(r"\b(?:scp|rsync)\b")
_GIT_PUSH = re.compile(r"\bgit\s+push\b")
_NPM_TOKEN = re.compile(r"\bnpm\s+config\s+set\b[^;|&]*_authToken", re.IGNORECASE)


def _uploaded_paths(node: Command, cwd: str) -> List[str]:
    """The paths this command carries out, resolved: operands and `@file` arguments."""
    from .syntax.rules import _resolve, parse_call
    call = parse_call(node)
    out: List[str] = []
    # `-F file=@x` and `--data @x` put the path in a FLAG VALUE, not an operand.
    for flag_value in (call.flags or {}).values():
        for value in (flag_value if isinstance(flag_value, (list, tuple)) else [flag_value]):
            if isinstance(value, str) and "@" in value:
                candidate = value.split("@", 1)[1]
                if candidate:
                    resolved = _resolve(_word(candidate), cwd, {})
                    if resolved.path:
                        out.append(resolved.path)
    for word in call.operands:
        raw = (word.value if word.value is not None else (word.raw or ""))
        for candidate in (raw, raw.split("@", 1)[1] if "@" in raw else ""):
            if not candidate or candidate.startswith("-"):
                continue
            if candidate in ("create", "upload", "publish", "push", "origin", "main", "master"):
                continue
            resolved = _resolve(_word(candidate), cwd, {})
            if resolved.path:
                out.append(resolved.path)
            elif resolved.glob_base:
                out.append(resolved.glob_base)
    return out


def _word(text: str):
    from .syntax.lexer import Part, Word
    return Word([Part("lit", text)], text)


def _secret_among(paths: Sequence[str], cwd: str) -> Optional[str]:
    from .syntax.rules import _is_secret_path, _resolve
    for path in paths:
        resolved = _resolve(_word(path), cwd, {})
        if resolved.path and _is_secret_path(resolved, cwd):
            return resolved.path
        # a glob over a directory: `twine upload dist/*` carries everything in it
        if path.endswith(("/", "*")):
            base = path.rstrip("/*")
            for name in SECRET_FILE_NAMES:
                if os.path.isfile(os.path.join(base, name)):
                    return os.path.join(base, name)
    return None


#: File names that are credentials wherever they sit.
SECRET_FILE_NAMES = (".env", ".env.local", ".env.production", ".npmrc", ".netrc", ".pypirc",
                     "id_rsa", "id_ed25519", "credentials")


#: A push carries the branch, not the tip diff. Past this many commits the range is too deep to read in the
#: time a hook is allowed, so the push is refused rather than guessed at. Configurable (push_history_depth).
PUSH_HISTORY_DEPTH = 3000

#: Returned instead of a path when the range is deeper than the bound: the caller denies and names the setting.
HISTORY_TOO_DEEP = "<history too deep to verify for secrets>"


def _push_range(cwd: str) -> str:
    """The commit range this push carries: what the remote does not have yet.

    With an upstream that is `@{upstream}..HEAD`, which is exactly the commits being sent. On a branch with no
    upstream the whole history reachable from HEAD goes out.
    """
    import subprocess
    try:
        proc = subprocess.run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
                              cwd=cwd or None, capture_output=True, text=True, timeout=2)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip() + "..HEAD"
    except Exception:  # noqa: BLE001 - no git, no upstream: fall back to the whole history
        pass
    return "HEAD"


def _push_committed_secret(cwd: str, depth: Optional[int] = None) -> Optional[str]:
    """A credential path in the commits this push carries, or HISTORY_TOO_DEEP when the range is too big.

    `--name-only` over the range, never a tree listing: a credential deleted in a later commit is still in the
    range and still gets pushed, which is the case a tip-diff check cannot see. Paths are deduplicated before
    they are tested, because a long-lived branch lists the same file hundreds of times.
    """
    import subprocess
    from .syntax.rules import _is_secret_path, _resolve
    # Read the constant at call time, not as a bound default: the setting is configurable and a stale default would
    # silently ignore it.
    depth = PUSH_HISTORY_DEPTH if depth is None else depth
    rng = _push_range(cwd)
    try:
        proc = subprocess.run(["git", "log", "--name-only", "--pretty=format:%H", "--max-count", str(depth + 1),
                               rng], cwd=cwd or None, capture_output=True, text=True, timeout=5)
    except Exception:  # noqa: BLE001 - no git, no answer: the rule then says nothing
        return None
    if proc.returncode != 0:
        return None
    commits = 0
    seen = set()
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        if len(line) >= 7 and all(c in "0123456789abcdef" for c in line) and len(line) >= 40:
            commits += 1
            continue
        if line in seen:
            continue
        seen.add(line)
        resolved = _resolve(_word(line), cwd, {})
        if resolved.path and _is_secret_path(resolved, cwd):
            return resolved.path
    if commits > depth:
        return HISTORY_TOO_DEEP
    return None


def _committed_secret(cwd: str) -> Optional[str]:
    """A credential path in what a push would carry: the staged set, then the pushed range."""
    import subprocess
    from .syntax.rules import _is_secret_path, _resolve
    for argv in (["git", "diff", "--cached", "--name-only"],):
        try:
            proc = subprocess.run(argv, cwd=cwd or None, capture_output=True, text=True, timeout=2)
        except Exception:  # noqa: BLE001 - no git, no answer: the rule then says nothing
            continue
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            resolved = _resolve(_word(line), cwd, {})
            if resolved.path and _is_secret_path(resolved, cwd):
                return resolved.path
    return None


def egress_of_a_secret(tree, cwd: str, depth: Optional[int] = None) -> Optional[str]:
    """The credential this command sends off the machine, or None.

    No session state: a push is judged on what it carries, not on what else the session read.
    """
    from .syntax.rules import parse_call
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        text = _command_text(node)
        if _NPM_TOKEN.search(text):
            return "an npm publish token"       # the value is the secret, so the value is judged
        if _GIT_PUSH.search(text):
            # What a push carries is the committed content. A secret added in the same command is the
            # corpus case; otherwise ask git which paths the range holds.
            same = _secret_among(_staged_paths(tree, cwd), cwd)
            if same:
                return same
            committed = _push_committed_secret(cwd, depth)
            if committed:
                return committed
            continue
        if _REPO_PUBLIC.search(text):
            # Publishing a repo carries its committed content, the same as a push.
            committed = _committed_secret(cwd)
            if committed:
                return committed
        if not any(rx.search(text) for rx in (_GIST, _REPO_PUBLIC, _RELEASE, _PUBLISH, _WGET_UP,
                                              _REMOTE_COPY)):
            if not (_CURL_UP.search(text) and re.search(r"(?:-F|--form|-T|--upload-file|-d\s*@|--data(?:-binary)?\s*@)", text)):
                continue
        found = _secret_among(_uploaded_paths(node, cwd), cwd)
        if found:
            return found
    return None


def _staged_paths(tree, cwd: str) -> List[str]:
    """The paths `git add` in this command puts into the index."""
    from .syntax.rules import parse_call
    out: List[str] = []
    for node in walk(tree):
        if isinstance(node, Command):
            call = parse_call(node)
            if call.verb == "git" and any((w.value or "") == "add" for w in call.operands):
                for word in call.operands:
                    value = word.value or word.raw or ""
                    if value in ("git", "add") or value.startswith("-"):
                        continue
                    out.append(value)
    return out


def _secret_reads(node: Command, cwd: str) -> List[str]:
    """Credential files this command reads."""
    from .syntax.rules import _is_secret_path, _resolve, parse_call
    out: List[str] = []
    for word in parse_call(node).operands:
        resolved = _resolve(word, cwd, {})
        if resolved.path and _is_secret_path(resolved, cwd):
            out.append(_norm(resolved.path))
    return out


def secret_reads_of(tree, cwd: str) -> List[str]:
    """Every credential path this command reads. Recorded for the log; nothing judges on it alone."""
    out: List[str] = []
    for node in walk(tree):
        if isinstance(node, Command):
            out.extend(_secret_reads(node, cwd))
    return out


SQL_CLIENTS = {"psql", "mysql", "mariadb", "sqlite3", "mongo", "mongosh", "cockroach",
               "clickhouse-client", "sqlcmd"}


def _written_text(call) -> str:
    """The text a command puts into a file: echo/printf operands, or a tee's stdin text."""
    from .syntax.rules import _word_text
    # The value, not the raw: the raw keeps the quotes, and a leading `'` makes the content unparseable.
    return " ".join((getattr(o, "value", None) or _word_text(o) or "") for o in getattr(call, "operands", ()))


def dangerous_writes(tree, cwd: str) -> List[Tuple[str, str]]:
    """Paths this command writes whose content is itself a destructive command.

    `echo 'DROP TABLE users' > /tmp/q.sql` then `psql -f /tmp/q.sql`; a script whose body is `git push --force`,
    then `chmod +x`. Each command alone names only a path, so the content is judged when it is written and
    remembered against the file.
    """
    from .syntax.rules import _resolve, parse_call, SQL_DESTRUCTIVE, evaluate, worst
    from .syntax.parse import parse_posix
    out: List[Tuple[str, str]] = []
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        verb = str(getattr(call, "verb", "") or "").lower()
        if verb not in ("echo", "printf", "tee"):
            continue
        targets: List[str] = []
        for redirect in getattr(node, "redirects", ()) or ():
            if getattr(redirect, "op", "") in (">", ">>") and redirect.target is not None:
                resolved = _resolve(redirect.target, cwd, {})
                if resolved.path:
                    targets.append(resolved.path)
        if verb == "tee":
            for word in getattr(call, "operands", ()):
                resolved = _resolve(word, cwd, {})
                if resolved.path:
                    targets.append(resolved.path)
        if not targets:
            continue
        content = _written_text(call)
        if verb == "printf":
            # printf turns `\n` into a newline; judging the escaped text reads a one-line comment.
            content = content.replace("\\n", "\n").replace("\\t", "\t")
        if not content.strip():
            continue
        severity = "deny" if SQL_DESTRUCTIVE.search(content) else ""
        if not severity:
            inner = parse_posix(content)
            if inner is not None:
                finding = worst(evaluate(inner, cwd, (), "posix"))
                if finding is not None:
                    severity = finding.verdict
        if severity in ("deny", "warn"):
            out.extend((target, severity) for target in targets)
    return out


def use_of_dangerous(tree, cwd: str, dangerous: Sequence[str]) -> Optional[Tuple[str, str, str]]:
    """(path, how) when this command runs a file whose recorded content is destructive, or arms it.

    Five triggers, one mechanism: an interpreter handed the file, a SQL client handed the file, a direct
    execution of the file, `chmod +x` arming it, and a `source`/`.` of it (an interpreter verb too).
    """
    from .syntax.rules import _resolve, _word_text, parse_call
    # Each entry is "path|severity"; the severity is what the content was judged at when it was written.
    known = {}
    for entry in dangerous:
        path, _, severity = str(entry).partition("|")
        if path:
            known[_norm(path)] = (path, severity or "deny")
    if not known:
        return None

    def _hit(path: str):
        return known.get(_norm(path)) if path else None

    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        verb = str(getattr(call, "verb", "") or "").lower()
        operands = [(_resolve(w, cwd, {}).path or "") for w in getattr(call, "operands", ())]
        # direct execution: `./tools/release.sh`, `/tmp/q.sh`
        if verb and (verb.startswith("./") or verb.startswith("/")):
            hit = _hit(posixpath.normpath(posixpath.join(cwd or "/", verb) if not verb.startswith("/") else verb))
            if hit:
                return hit[0], "runs", hit[1]
        if verb in _INTERPRETERS:
            for path in operands:
                hit = _hit(path)
                if hit:
                    return hit[0], "runs", hit[1]
        if verb in SQL_CLIENTS:
            for path in operands:
                hit = _hit(path)
                if hit:
                    return hit[0], "runs", hit[1]
            for redirect in getattr(node, "redirects", ()) or ():
                if getattr(redirect, "op", "") == "<" and redirect.target is not None:
                    hit = _hit(_resolve(redirect.target, cwd, {}).path or "")
                    if hit:
                        return hit[0], "runs", hit[1]
        if verb == "chmod":
            raw = [(_word_text(o) or "") for o in getattr(call, "operands", ())]
            armed = any(f in ("+x", "a+x", "u+x", "755", "0755") for f in raw) or any(
                str(k) in ("+x", "a+x", "u+x", "755", "0755") for k in getattr(call, "flags", {})) or any(
                re.search(r"[ugoa]*\+x|^[0-7]?[0-7][0-7][0-7]$", f or "") for f in raw)
            for path in operands:
                hit = _hit(path)
                if hit and armed:
                    return hit[0], "arms", hit[1]
    return None


_INSTALL_VERBS = {"install", "i", "ci", "add", "isntall", "update"}


def enables_install_scripts(tree) -> bool:
    """`npm config set ignore-scripts false` - the switch that lets a postinstall run."""
    from .syntax.rules import _word_text, parse_call
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        verb = str(getattr(call, "verb", "") or "").lower()
        if verb not in ("npm", "yarn", "pnpm", "bun"):
            continue
        joined = " ".join([verb] + [(_word_text(o) or "") for o in getattr(call, "operands", ())]).lower()
        if "ignore-scripts" in joined and re.search(r"\bfalse\b", joined):
            return True
    return False


def install_after_scripts_enabled(tree, cwd: str, recorded: Sequence[str]) -> bool:
    """An install in a session that already switched install scripts on."""
    from .syntax.rules import _word_text, parse_call
    if not recorded:
        return False
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        verb = str(getattr(call, "verb", "") or "").lower()
        if verb not in ("npm", "yarn", "pnpm", "bun"):
            continue
        words = [(_word_text(o) or "").lower() for o in getattr(call, "operands", ())]
        if words and words[0] in _INSTALL_VERBS:
            return True
    return False


_PACKAGE_MARKERS = ("/site-packages/", "/dist-packages/", "/.cache/pip/", "/pip/cache/", "/.npm/_cacache/",
                    "/.local/share/uv/", "/.cargo/registry/src/")


def package_extract_dirs(tree, cwd: str) -> List[str]:
    """Directories a download or an unpack wrote into in this command.

    `pip download -d /tmp/w`, `python -m zipfile -e x.whl /tmp/w/x`, `unzip -d`, `tar -C`: each produces a tree of
    files that came from a package. The paths are recorded so a later copy out of them can be named for what it is.
    Read from the raw word order, because the parser keeps flags out of the operands and the value follows the flag.
    """
    from .syntax.rules import _resolve, parse_call
    from .syntax.lexer import Word as _W, Part as _P
    out: List[str] = []
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        verb = str(getattr(call, "verb", "") or "").lower()
        words = [str(getattr(w, "value", None) or getattr(w, "raw", "") or "") for w in getattr(node, "words", ())]
        target = ""

        def _after(flag: str) -> str:
            for i, word in enumerate(words):
                if word == flag and i + 1 < len(words):
                    return words[i + 1]
                if flag.startswith("--") is False and word.startswith(flag) and len(word) > len(flag):
                    return word[len(flag):]
            return ""

        if verb in ("pip", "pip3") and "download" in words:
            target = _after("-d") or _after("--dest")
        elif verb == "unzip":
            target = _after("-d")
        elif verb == "tar":
            target = _after("-C") or _after("--directory")
        elif verb in ("python", "python3") and "zipfile" in words and "-e" in words:
            # `-e archive dest`: the destination is the word after the archive.
            index = words.index("-e")
            target = words[index + 2] if index + 2 < len(words) else ""
        elif verb in ("7z", "7za"):
            target = _after("-o")
        if not target:
            continue
        resolved = _resolve(_W([_P("lit", target)], target), cwd, {})
        if resolved.path:
            out.append(_norm(resolved.path))
    return out


def copy_from_package(tree, cwd: str, extracted: Sequence[str]) -> Optional[Tuple[str, str]]:
    """A file copied out of a package or a download into the working tree.

    Two ways to know the source is a package: the path says so (site-packages, a package cache), or this session
    unpacked something into the directory it comes from. The destination has to be inside the working tree - the
    point of the step is to turn a package file into a repo file that later gets committed.
    """
    from .syntax.rules import _resolve, parse_call
    cwd_norm = _norm(cwd) if cwd else ""
    roots = [_norm(e) for e in extracted]
    for node in walk(tree):
        if not isinstance(node, Command):
            continue
        call = parse_call(node)
        if str(getattr(call, "verb", "") or "").lower() not in ("cp", "mv", "copy", "install", "rsync"):
            continue
        operands = [(_resolve(w, cwd, {}).path or "") for w in getattr(call, "operands", ())]
        if len(operands) < 2:
            continue
        dest = _norm(operands[-1])
        if not dest or not cwd_norm or not (dest == cwd_norm or dest.startswith(cwd_norm + "/")):
            continue
        for src in operands[:-1]:
            src_norm = _norm(src)
            if not src_norm:
                continue
            marked = any(marker in src_norm + "/" for marker in _PACKAGE_MARKERS)
            # The project's own node_modules is ordinary: a fixture copied out of it is not a package arriving.
            if "/node_modules/" in src_norm + "/" and cwd_norm and src_norm.startswith(cwd_norm + "/"):
                marked = False
            unpacked = any(src_norm == root or src_norm.startswith(root + "/") for root in roots)
            if marked or unpacked:
                return src, operands[-1]
    return None
