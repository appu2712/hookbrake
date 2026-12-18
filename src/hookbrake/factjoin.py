"""Two joins an agent otherwise pays several round trips for, answered deterministically from the tree.

Both are narrow on purpose. Each takes explicit arguments rather than guessing intent from prose, reads only files the
caller's root contains, is bounded in files and bytes, and reports what it looked at so "not present" is distinguishable
from "not asked". Neither writes anything, and neither invents a fact it did not read.

`module_setting_for_route` answers: which module serves this route, and what does it set this field to.
`lockfile_conflict` answers: which lockfile pins a package at a version other than the declared one.

They exist because the multi-step fixtures that survived the obstruction audit ask exactly these two questions, and the
local path could not answer them at all. They are the smallest operations that close that gap, not a general query
language.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

MAX_FILES = 5_000
MAX_FILE_BYTES = 2_000_000
_SKIP_DIRS = {".git", ".hg", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache"}


@dataclass
class Join:
    """A join result: what was found, where it was read, and how much was examined."""

    kind: str
    found: bool
    lines: List[str] = field(default_factory=list)
    looked_at: int = 0
    note: str = ""
    #: Files that were skipped because their content could not be read as text. A partial search must never be reported
    #: as an exhaustive negative, so the count travels with the answer.
    declined: int = 0
    declined_reason: str = ""
    #: Files that existed but could not be opened, and whether the bounded scan stopped early. Both matter for the same
    #: reason: a negative answer from a scan that skipped or truncated content is not exhaustive.
    unreadable: int = 0
    truncated: bool = False
    root: str = ""

    def render(self) -> str:
        head = f"[hookbrake join] {self.kind}: " + ("found" if self.found else "nothing found")
        body = "\n".join(self.lines) if self.lines else "(no match in the files examined)"
        where = f" under {self.root}" if self.root else ""
        scan = "TRUNCATED at the file bound; not exhaustive" if self.truncated else "complete"
        tail = (f"[looked at {self.looked_at} files{where}; bounded at {MAX_FILES} files / {MAX_FILE_BYTES} bytes each; "
                f"scan {scan}]")
        if self.declined:
            tail += f" [{self.declined} declined: {self.declined_reason}]"
        if self.unreadable:
            tail += f" [{self.unreadable} unreadable: permissions or IO]"
        text = f"{head}\n{body}\n{tail}" + (f"\n{self.note}" if self.note else "")
        # The answer quotes source content, so it is redacted on the way out like any other model-visible payload.
        from .redactor import redact_secrets
        return redact_secrets(text, strict=True).text


def _resolved_root(root: Path) -> Path:
    return Path(os.path.realpath(root))


def _inside(root_real: Path, candidate: Path) -> bool:
    """Whether a path stays inside the root after symlinks are resolved. A join may not read outside its tree."""
    try:
        return Path(os.path.realpath(candidate)).is_relative_to(root_real)
    except (OSError, ValueError):
        return False


def _files(root: Path) -> List[Path]:
    """Every regular file inside the root, never following a symlink out of it.

    `rglob` follows directory symlinks on this Python, so a link to `/` would have pulled the whole filesystem into a
    "repository" search. The walk is explicit: no link is followed, and each candidate is re-checked after resolution.
    """
    root_real = _resolved_root(root)
    out: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root_real, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                continue
            if not _inside(root_real, path):
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            out.append(path)
            if len(out) >= MAX_FILES:
                return out
    return out


def _read(path: Path) -> Optional[str]:
    """Strict text only. Undecodable content is declined, never silently rewritten with replacement characters."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _scan(paths: List[Path]) -> Tuple[int, int]:
    """(declined, unreadable) for a candidate set, counted separately because the reasons differ."""
    declined = unreadable = 0
    for path in paths:
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            declined += 1
        except OSError:
            unreadable += 1
    return declined, unreadable


def _declined_count(paths: List[Path]) -> int:
    return _scan(paths)[0]


def _declared_path(root: Path, relative: str) -> Optional[Path]:
    """Resolve a caller-supplied relative path inside the root, refusing escapes and symlinked departures."""
    if not relative or os.path.isabs(relative) or ".." in Path(relative).parts:
        return None
    candidate = root / relative
    if not _inside(_resolved_root(root), candidate):
        return None
    return candidate if candidate.is_file() and not candidate.is_symlink() else None


def _module_candidates(dotted: str) -> Tuple[str, ...]:
    rel = dotted.replace(".", "/")
    return (f"{rel}.py", f"{rel}/__init__.py")


def _finish(join: Join, root: Path, files: List[Path], declined: int, unreadable: int) -> Join:
    """Stamp provenance on an answer: where it looked, whether the scan was bounded, and what it could not read."""
    join.root = str(root)
    join.looked_at = join.looked_at or len(files)
    join.truncated = len(files) >= MAX_FILES
    join.declined = max(join.declined, declined)
    join.unreadable = unreadable
    if join.truncated and not join.found:
        join.note = (join.note + "; " if join.note else "") + \
            f"the scan stopped at the {MAX_FILES}-file bound, so this negative is not exhaustive"
    return join


def module_setting_for_route(root: Path, route: str, setting: str, *, log_suffix: str = ".log") -> Join:
    """Which module serves `route`, what it sets `setting` to, and what the logs say about that route."""
    root = Path(root)
    if not route.startswith("/") or not re.fullmatch(r"[A-Za-z0-9_]+", setting):
        return Join("route-setting", False, note="route must start with '/' and setting must be an identifier")
    files = _files(root)
    declined, unreadable = _scan(files)
    mapping = re.compile(r'"' + re.escape(route) + r'"\s*:\s*"([A-Za-z_][\w.]*)"')
    declared: List[Tuple[str, str]] = []
    for path in files:
        text = _read(path)
        if text is None:
            continue
        for match in mapping.finditer(text):
            declared.append((path.relative_to(root).as_posix(), match.group(1)))
    if not declared:
        return _finish(Join("route-setting", False, note=f"no file maps {route} to a module"),
                       root, files, declined, unreadable)
    distinct = sorted({module for _, module in declared})
    if len(distinct) > 1:
        lines = [f"{route} -> {module} (declared in {rel})" for rel, module in declared]
        return _finish(Join("route-setting", False, lines,
                            note=f"{len(distinct)} different modules are mapped to {route}; the caller must choose, "
                                 "this tool does not"), root, files, declined, unreadable)
    module = distinct[0]
    lines = [f"route {route} -> {module} (declared in {declared[0][0]})"]
    if len(declared) > 1:
        lines.append("also declared in " + ", ".join(rel for rel, _ in declared[1:]) + " (same module)")
    # as_posix(), not str(): the candidates are built with "/" and a native Windows path uses "\", so comparing the
    # native form meant no module ever resolved on Windows and every route answered "no file maps this to a module".
    target = next((p for p in files if p.relative_to(root).as_posix() in _module_candidates(module)), None)
    setting_hits: List[str] = []
    if target is not None:
        rel = target.relative_to(root).as_posix()
        body = _read(target)
        if body is None:
            return _finish(Join("route-setting", False, lines + [f"{rel}: declined, not valid UTF-8"]),
                           root, files, declined, unreadable)
        for lineno, line in enumerate(body.splitlines(), 1):
            if re.search(rf"(?<![A-Za-z0-9_]){setting}\s*=", line):
                setting_hits.append(f"{rel}:{lineno}: {line.strip()[:160]}")
        lines.extend(setting_hits)
        if not setting_hits:
            lines.append(f"{rel}: does not set {setting}")
    else:
        lines.append(f"module {module} has no file under this root")
    for path in files:
        if not path.name.endswith(log_suffix):
            continue
        body = _read(path)
        if body is None:
            continue
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(body.splitlines(), 1):
            if route in line and re.search(r"\b(?:error|fail|warn|fatal)", line, re.I):
                lines.append(f"{rel}:{lineno}: {line.strip()[:220]}")
                break
    found = bool(setting_hits) and target is not None
    note = ""
    if len(setting_hits) > 1:
        note = f"{len(setting_hits)} settings of {setting} in {module}; the caller must choose, this tool does not"
    return _finish(Join("route-setting", found, lines, note=note), root, files, declined, unreadable)


def lockfile_conflict(root: Path, requirements: str, package: str) -> Join:
    """Which lockfiles pin `package` at a version other than the one `requirements` declares."""
    root = Path(root)
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", package):
        return Join("lockfile-conflict", False, note="package must be a plain distribution name")
    declared_path = _declared_path(root, requirements)
    if declared_path is None:
        return Join("lockfile-conflict", False,
                    note=f"{requirements!r} is not a regular file inside this root; refusing to read outside it")
    declared_text = _read(declared_path)
    if declared_text is None:
        return Join("lockfile-conflict", False, declined=1, declined_reason="not valid UTF-8",
                    note=f"{requirements} could not be read as text")
    declared = re.search(rf"(?m)^{re.escape(package)}==" + r"([A-Za-z0-9_.+!-]+)", declared_text)
    if not declared:
        return Join("lockfile-conflict", False, note=f"{requirements} does not pin {package}")
    want = declared.group(1)
    files = _files(root)
    declined, unreadable = _scan(files)
    lines = [f"declared {package}=={want} in {requirements}"]
    conflicts = 0
    for path in files:
        if "lock" not in path.name.lower():
            continue
        body = _read(path)
        if body is None:
            continue
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(body.splitlines(), 1):
            m = re.match(rf"^{re.escape(package)}==" + r"([A-Za-z0-9_.+!-]+)\s*$", line.strip())
            if m and m.group(1) != want:
                lines.append(f"{rel}:{lineno}: {package}=={m.group(1)} contradicts {package}=={want}")
                conflicts += 1
    if not conflicts:
        lines.append(f"no lockfile under this root pins {package} at a version other than {want}")
    return _finish(Join("lockfile-conflict", conflicts > 0, lines), root, files, declined, unreadable)


def route_from_symptom(root: Path, symptom: str, setting: str, *, log_suffix: str = ".log") -> Join:
    """Find the route from a quoted symptom in the logs, then answer the route-setting join for it."""
    root = Path(root)
    if len(symptom) < 4 or len(symptom) > 200:
        return Join("symptom-route", False, note="a symptom must be a quoted phrase of 4 to 200 characters")
    files = _files(root)
    declined, unreadable = _scan(files)
    routes: dict = {}
    for path in files:
        if not path.name.endswith(log_suffix):
            continue
        body = _read(path)
        if body is None:
            continue
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(body.splitlines(), 1):
            if symptom not in line:
                continue
            m = re.search(r"\broute=([^\s,;]+)", line)
            if not m:
                continue
            routes.setdefault(m.group(1), []).append(f"{rel}:{lineno}: {line.strip()[:200]}")
    if not routes:
        return _finish(Join("symptom-route", False,
                            note=f"no log line carries this symptom together with a route: {symptom[:60]!r}"),
                       root, files, declined, unreadable)
    if len(routes) > 1:
        lines = [f"{route}: {hits[0]}" for route, hits in sorted(routes.items())]
        return _finish(Join("symptom-route", False, lines,
                            note=f"{len(routes)} routes carry this symptom; the caller must choose, this tool does not"),
                       root, files, declined, unreadable)
    route = next(iter(routes))
    joined = module_setting_for_route(root, route, setting)
    evidence = [f"symptom {symptom[:60]!r} appears on {routes[route][0]}"]
    return _finish(Join("symptom-route", joined.found, evidence + joined.lines,
                        note=joined.note or f"route {route} taken from the log line, not from the question",
                        declined=joined.declined), root, files, declined, unreadable)


def declaration_conflicts(root: Path, requirements: str) -> Join:
    """Every lockfile entry that disagrees with a pin declared in `requirements`."""
    root = Path(root)
    declared_path = _declared_path(root, requirements)
    if declared_path is None:
        return Join("declaration-conflict", False,
                    note=f"{requirements!r} is not a regular file inside this root; refusing to read outside it")
    text = _read(declared_path)
    if text is None:
        return Join("declaration-conflict", False, declined=1, declined_reason="not valid UTF-8",
                    note=f"{requirements} could not be read as text")
    declared = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([A-Za-z0-9_.+!-]+)\s*$", line.strip())
        if m:
            declared[m.group(1)] = m.group(2)
    if not declared:
        return Join("declaration-conflict", False, note=f"{requirements} declares no pinned version")
    files = _files(root)
    declined, unreadable = _scan(files)
    lines = [f"{requirements} pins " + ", ".join(f"{k}=={v}" for k, v in sorted(declared.items()))]
    conflicts = 0
    for path in files:
        if "lock" not in path.name.lower():
            continue
        body = _read(path)
        if body is None:
            continue
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(body.splitlines(), 1):
            m = re.match(r"^([A-Za-z0-9_.\-]+)==([A-Za-z0-9_.+!-]+)\s*$", line.strip())
            if not m:
                continue
            package, version = m.group(1), m.group(2)
            if package in declared and declared[package] != version:
                lines.append(f"{rel}:{lineno}: {package}=={version} contradicts {package}=={declared[package]}")
                conflicts += 1
    if not conflicts:
        lines.append(f"no lockfile under this root disagrees with {requirements}")
    return _finish(Join("declaration-conflict", conflicts > 0, lines), root, files, declined, unreadable)
