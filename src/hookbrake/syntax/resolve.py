"""Where a word points.

A word is resolved to a canonical path before any rule looks at it, so `link/x` where link points
into a protected folder, `/etc//passwd`, `/etc/./passwd` and a macOS `/var/...` alias all compare
equal to the path they name. Both sides are resolved: the operand and the pattern it is checked
against.

Path identity is decided by the shape of the string, not by the machine the hook runs on: a Windows
drive path (`C:\\x`, `C:/x`), a UNC path (`\\\\server\\share`) and a device path (`\\\\.\\`, `\\\\?\\`)
are paths everywhere.

Nothing here touches the filesystem except `os.path.realpath` and the passwd lookup for `~user`.
"""

from __future__ import annotations

import fnmatch
import os
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .lexer import Word

_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_UNC = re.compile(r"^\\\\[^\\/]+[\\/]")
_DEVICE = re.compile(r"^\\\\[.?]\\")
_TILDE_USER = re.compile(r"^~([A-Za-z0-9._-]+)(/|$)")


@dataclass
class ResolvedWord:
    raw: str
    value: Optional[str]                 # literal value, or None when it depends on runtime state
    kind: str                            # "literal" | "dynamic" | "glob"
    path: Optional[str] = None           # canonical path when the word names a file
    glob_base: Optional[str] = None      # for a glob: the directory part before the first glob char
    is_path: bool = False
    windows: bool = False                # a drive, UNC or device path
    resolved_from: str = ""              # the value the path was built from, before resolution
    real: Optional[str] = None           # the same path with symlinks resolved, when it differs

    @property
    def unresolved(self) -> bool:
        return self.kind == "dynamic"


def is_windows_path(text: str) -> bool:
    if re.match(r"^[A-Za-z]:$", text):     # a bare drive root: C:
        return True
    return bool(_DRIVE.match(text) or _UNC.match(text) or _DEVICE.match(text))


def looks_like_path(text: str) -> bool:
    """A word names a file when it has a separator, a leading dot or tilde, or a drive prefix."""
    if not text:
        return False
    if is_windows_path(text):
        return True
    if text in (".", ".."):
        return True
    if text.startswith(("/", "./", "../", "~")):
        return True
    if "/" in text or "\\" in text:
        return True
    if re.match(r"^\.[A-Za-z0-9_.-]+$", text):   # .env, .gitignore
        return True
    return False


_UNSET = object()
_pwd_module: Any = _UNSET


def _pwd():
    """The `pwd` module, or None where the platform has no passwd database.

    Imported lazily because a module-scope `import pwd` fails the whole package on Windows, which
    `tests/test_no_posix_only_attributes.py` pins. Remembered because on Windows that import fails every single time
    and Python does not cache a failed import: `canonical("~", ...)` runs for every path a rule judges, so a delete
    that names 6666 operands re-ran the import machinery 13,332 times - 482,174 `find_spec` calls, 3.4s of `stat`, and
    10s of CPU for one check on a hosted Windows runner (PERF-1). On Linux the import succeeds and is then a
    `sys.modules` lookup, which is why the same shape cost a second there and ten here.
    """
    global _pwd_module
    if _pwd_module is _UNSET:
        try:
            import pwd as module
        except Exception:       # no passwd database: Windows, and some containers
            module = None
        _pwd_module = module
    return _pwd_module


def _passwd_home(user) -> Optional[str]:
    """The home directory from the passwd database, or None when there is no answer to give."""
    module = _pwd()
    if module is None:
        return None
    if user is None:
        return None
    try:
        if isinstance(user, int):
            return module.getpwuid(user).pw_dir
        return module.getpwnam(user).pw_dir
    except Exception:           # no such user, or no passwd entry for this one
        return None


def expand_tilde(text: str) -> str:
    """Expand ~ and ~user from the passwd database, not from $HOME, so a hostile HOME cannot move it."""
    if not text.startswith("~"):
        return text
    if text == "~" or text.startswith("~/") or text.startswith("~\\"):
        # getattr, not os.getuid(): a Windows payload judged on Windows has no getuid, and a rule that raises while
        # looking for the home directory is a rule that does not run.
        getuid = getattr(os, "getuid", None)
        home = _passwd_home(getuid() if getuid is not None else None)
        if home is None:
            home = os.path.expanduser("~")
        return home + text[1:].replace("\\", "/")
    m = _TILDE_USER.match(text)
    if m:
        home = _passwd_home(m.group(1))
        if home is None:
            return text
        return home + text[m.end(1):]
    return text


def _is_windows_host() -> bool:
    """A seam for the one place the platform decides behaviour, so a test can ask what Windows would do."""
    return os.name == "nt"


def canonical(path: str, cwd: str, resolve_links: bool = True) -> str:
    """Absolute, normalised, and with symlinks resolved on both sides."""
    text = expand_tilde(path)
    if is_windows_path(text):
        # A Windows path is compared as written: the hook may run anywhere, and normcase + normpath
        # is the whole identity rule on that platform. Links are followed only on Windows itself, and only when
        # the caller asked: without this, `real` was always equal to `path` for a Windows target, so a delete
        # through a link into a system tree could never be seen there.
        folded = os.path.normcase(os.path.normpath(text))
        if resolve_links and _is_windows_host():
            try:
                return os.path.normcase(os.path.normpath(os.path.realpath(folded)))
            except OSError:
                return folded
        return folded
    if os.name == "nt" or is_windows_path(cwd or ""):
        # The Windows branch runs when the platform is Windows OR when the working directory in the payload is a
        # Windows path. The second case is not hypothetical: a hook can be asked to judge a Windows payload from a
        # POSIX process (WSL, a remote runner, a test), and before this the join below used os.path.join with
        # posixpath.normpath, which treats a whole `C:\x\y` as one segment - `../..` then collapsed to `..` and the
        # delete rules saw a target of `..` instead of the directory above the project.
        # On Windows a POSIX-style absolute path names a POSIX system path - `/etc/passwd` is not `D:\etc\passwd`.
        # Resolving it with os.path turned it into a drive path, which then matched no system root and no protected
        # pattern: that is how `rm -rf /usr/*` and the protected-path cases passed on Windows. Keep the POSIX shape
        # and normalise the working directory's separators so a relative word still joins correctly.
        base = (cwd or os.getcwd()).replace("\\", "/")
        joined = text if text.startswith("/") else posixpath.join(base, text)
        return posixpath.normpath(joined)
    if not os.path.isabs(text):
        text = os.path.join(cwd or os.getcwd(), text)
    text = posixpath.normpath(text)
    if resolve_links:
        try:
            text = os.path.realpath(text)
        except OSError:
            pass
    return text


def resolve_word(word: Word, cwd: str, variables: Optional[Dict[str, str]] = None) -> ResolvedWord:
    """Resolve one word. A word built from an unknown variable stays unresolved, never guessed."""
    value = word.value
    if value is None and variables:
        value = _substitute_known(word, variables)
    if value is None:
        return ResolvedWord(word.raw, None, "dynamic", is_path=True)

    if word.glob:
        base = _glob_base(value)
        return ResolvedWord(word.raw, value, "glob", glob_base=canonical(base, cwd) if base else canonical(".", cwd),
                            is_path=True)

    if not looks_like_path(value):
        return ResolvedWord(word.raw, value, "literal", is_path=False)

    # `path` stays the logical path: the rules that ask "is this a system root" mean the path the user
    # wrote, and on macOS realpath rewrites /etc to /private/etc and /home to /System/Volumes/Data/home,
    # which would invert both verdicts. `real` is kept for the protected-path comparison, where a
    # symlink must not be a way around a protected folder.
    logical = canonical(value, cwd, resolve_links=False)
    real = canonical(value, cwd)
    return ResolvedWord(word.raw, value, "literal", path=logical,
                        is_path=True, windows=is_windows_path(value), resolved_from=value,
                        real=real if real != logical else None)


def _glob_base(value: str) -> str:
    """The directory a glob starts in: `/tmp/*` -> /tmp, `/*` -> /, `./*` -> ., `*.py` -> ."""
    for i, ch in enumerate(value):
        if ch in "*?[":
            head = value[:i]
            # a Windows path globs from its own directory: `.\\build\\*.obj` starts in .\\build
            cut = max(head.rfind("/"), head.rfind("\\"))
            if cut >= 0:
                base = head[:cut]
                return base or "/"
            return "."
    return ""


def _substitute_known(word: Word, variables: Dict[str, str]) -> Optional[str]:
    """Replace parameters that were assigned earlier in the same command, if every one is known."""
    out: List[str] = []
    for part in word.parts:
        if part.kind in ("lit", "sq"):
            out.append(part.text)
        elif part.kind == "esc":
            out.append(part.text[-1:])
        elif part.kind == "param":
            name = part.name or ""
            if name not in variables:
                return None
            out.append(variables[name])
        elif part.kind == "dq":
            inner: List[str] = []
            for q in part.parts:
                if q.kind in ("lit", "sq"):
                    inner.append(q.text)
                elif q.kind == "param":
                    name = q.name or ""
                    if name not in variables:
                        return None
                    inner.append(variables[name])
                else:
                    return None
            out.append("".join(inner))
        else:
            return None
    return "".join(out)


def _fold_path(path: str) -> str:
    """One spelling of a path for comparison: forward slashes, no trailing slash, case folded for a Windows path.

    A protected entry and the command's target are built by different routes - the entry from the config, the target
    from a word - and on Windows the entry is often written with backslashes while the command uses either. Compared
    as strings, `C:\\Users\\me\\data\\x` did not start with `C:\\Users\\me\\data` and a delete inside a protected folder was
    allowed; the same delete written with a forward slash was denied.
    """
    folded = (path or "").replace("\\", "/").rstrip("/")
    return folded.lower() if is_windows_path(folded) else folded


def is_protected(path: str, patterns: Sequence[str], cwd: str = "") -> Optional[str]:
    """True when `path` is inside one of the protected patterns. Both sides are resolved first."""
    if not path:
        return None
    target = canonical(path, cwd, resolve_links=False)
    # The same folder can be named through a symlink: on macOS /var is /private/var, and a user's
    # protected entry may be written either way. Compare both spellings of both sides.
    try:
        real_target = os.path.realpath(target)
    except OSError:
        real_target = target
    for pattern in patterns:
        raw = str(pattern).strip()
        if not raw:
            continue
        expanded = expand_tilde(raw)
        if any(ch in expanded for ch in "*?["):
            base = canonical(_glob_base(expanded) or ".", cwd, resolve_links=False)
            if fnmatch.fnmatch(target, canonical(expanded, cwd, resolve_links=False)) \
                    or _fold_path(target) == _fold_path(base) \
                    or _fold_path(target).startswith(_fold_path(base) + "/"):
                return raw
            continue
        root = canonical(expanded, cwd, resolve_links=False)
        try:
            real_root = os.path.realpath(root)
        except OSError:
            real_root = root
        for candidate, base in ((target, root), (real_target, real_root), (real_target, root), (target, real_root)):
            if _fold_path(candidate) == _fold_path(base) \
                    or _fold_path(candidate).startswith(_fold_path(base) + "/"):
                return raw
    return None
