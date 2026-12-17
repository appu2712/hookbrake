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

    def render(self) -> str:
        head = f"[hookbrake join] {self.kind}: " + ("found" if self.found else "nothing found")
        body = "\n".join(self.lines) if self.lines else "(no match in the files examined)"
        tail = f"[looked at {self.looked_at} files; bounded at {MAX_FILES} files / {MAX_FILE_BYTES} bytes each]"
        return f"{head}\n{body}\n{tail}" + (f"\n{self.note}" if self.note else "")


def _files(root: Path) -> List[Path]:
    out: List[Path] = []
    for path in sorted(root.rglob("*")):
        if len(out) >= MAX_FILES:
            break
        if not path.is_file():
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        out.append(path)
    return out


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _module_candidates(dotted: str) -> Tuple[str, ...]:
    rel = dotted.replace(".", "/")
    return (f"{rel}.py", f"{rel}/__init__.py")


def module_setting_for_route(root: Path, route: str, setting: str, *, log_suffix: str = ".log") -> Join:
    """Which module serves `route`, what it sets `setting` to, and what the logs say about that route.

    The route-to-module mapping is read from whatever file declares it; nothing about the layout is assumed beyond a
    quoted route key mapping to a quoted dotted module path.
    """
    root = Path(root)
    if not route.startswith("/") or not re.fullmatch(r"[A-Za-z0-9_]+", setting):
        return Join("route-setting", False, note="route must start with '/' and setting must be an identifier")
    files = _files(root)
    mapping = re.compile(r'"' + re.escape(route) + r'"\s*:\s*"([A-Za-z_][\w.]*)"')
    source_file = module = ""
    for path in files:
        text = _read(path)
        if not text:
            continue
        m = mapping.search(text)
        if m:
            source_file, module = str(path.relative_to(root)), m.group(1)
            break
    if not module:
        return Join("route-setting", False, looked_at=len(files),
                    note=f"no file maps {route} to a module")
    lines = [f"route {route} -> {module} (declared in {source_file})"]
    target = next((p for p in files if str(p.relative_to(root)) in _module_candidates(module)), None)
    setting_hits: List[str] = []
    if target is not None:
        rel = str(target.relative_to(root))
        for lineno, line in enumerate((_read(target) or "").splitlines(), 1):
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
        rel = str(path.relative_to(root))
        for lineno, line in enumerate((_read(path) or "").splitlines(), 1):
            if route in line and re.search(r"\b(?:error|fail|warn|fatal)", line, re.I):
                lines.append(f"{rel}:{lineno}: {line.strip()[:220]}")
                break
    found = bool(setting_hits) and target is not None
    note = ""
    if len(setting_hits) > 1:
        note = f"{len(setting_hits)} settings of {setting} in {module}; the caller must choose, this tool does not"
    return Join("route-setting", found, lines, len(files), note)


def lockfile_conflict(root: Path, requirements: str, package: str) -> Join:
    """Which lockfiles pin `package` at a version other than the one `requirements` declares."""
    root = Path(root)
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", package):
        return Join("lockfile-conflict", False, note="package must be a plain distribution name")
    declared_path = root / requirements
    declared_text = _read(declared_path) if declared_path.is_file() else None
    if declared_text is None:
        return Join("lockfile-conflict", False, note=f"no {requirements} under this root")
    declared = re.search(rf"(?m)^{re.escape(package)}==" + r"([A-Za-z0-9_.+!-]+)", declared_text)
    if not declared:
        return Join("lockfile-conflict", False, note=f"{requirements} does not pin {package}")
    want = declared.group(1)
    files = _files(root)
    lines = [f"declared {package}=={want} in {requirements}"]
    conflicts = 0
    for path in files:
        rel = str(path.relative_to(root))
        if "lock" not in path.name.lower():
            continue
        text = _read(path)
        if not text:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            m = re.match(rf"^{re.escape(package)}==" + r"([A-Za-z0-9_.+!-]+)\s*$", line.strip())
            if m and m.group(1) != want:
                lines.append(f"{rel}:{lineno}: {package}=={m.group(1)} contradicts {package}=={want}")
                conflicts += 1
    if not conflicts:
        lines.append(f"no lockfile under this root pins {package} at a version other than {want}")
    return Join("lockfile-conflict", conflicts > 0, lines, len(files))
