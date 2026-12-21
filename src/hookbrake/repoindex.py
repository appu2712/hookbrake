"""Repository intelligence: a deterministic Python symbol index with exact source recovery.

The point is not to hold the repository in context. It is to answer "where is this defined, and what exactly does it
say" without injecting whole files, and to be certain the answer is current. Three rules decide the design:

* **The index is a map, the file is the source of truth.** A retrieval always re-reads the file and checks its hash
  against the indexed one. If they differ the file is re-indexed before anything is served, so a stale answer is
  impossible rather than unlikely.
* **Only the standard library.** Parsing uses `ast`; there is no dependency and no model call.
* **Stay out of what is not ours.** Ignored directories, symlinks, protected paths and sensitive files are skipped, and
  the index records why, so a miss is explainable.
"""

from __future__ import annotations

import ast
import hashlib
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

INDEX_VERSION = "repo-index-1"

IGNORED_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env", "dist", "build",
                ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "site-packages", ".idea", ".vscode"}
SENSITIVE_NAMES = {".env", ".netrc", ".pypirc", "id_rsa", "id_ed25519", "credentials"}
SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS file (
    path TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    mtime REAL NOT NULL,
    language TEXT NOT NULL DEFAULT 'python',
    parsed INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS symbol (
    path TEXT NOT NULL,
    name TEXT NOT NULL,
    qualname TEXT NOT NULL,
    kind TEXT NOT NULL,
    line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    col INTEGER NOT NULL DEFAULT 0,
    doc TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (path, qualname, kind, line)
);
CREATE INDEX IF NOT EXISTS symbol_name ON symbol(name);
CREATE TABLE IF NOT EXISTS import (
    path TEXT NOT NULL,
    module TEXT NOT NULL,
    PRIMARY KEY (path, module)
);
"""


@dataclass(frozen=True)
class Symbol:
    path: str
    name: str
    qualname: str
    kind: str
    line: int
    end_line: int
    col: int = 0
    doc: str = ""

    def render(self) -> str:
        doc = f" - {self.doc}" if self.doc else ""
        return f"{self.kind} {self.qualname} @{self.path}:{self.line}-{self.end_line}{doc}"


def index_path(root: Path) -> Path:
    """The index for a repository lives outside the tree, in the HookBrake home, keyed by the tree's identity.

    The base comes from the config, not from an expression of its own. It used to be
    `HOOKBRAKE_HOME or Path.home()/".hookbrake"`, which disagreed with config._default_home() on a fresh install:
    building an index created ~/.hookbrake, and _default_home()'s "an existing install keeps its history" test then
    saw a directory that had not existed a moment earlier and moved the whole install into it - orphaning the config,
    action log, state.db and artifacts, and silently reverting the user's settings.
    """
    from .config import _default_home

    base = Path(_default_home())
    digest = hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:16]
    return base / f"repo-index-{digest}.sqlite3"


def repo_identity(root: Path) -> str:
    """Stable identity for a tree: its resolved path. Not a session, not a workspace name."""
    return hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:16]


class ConcurrentModification(RuntimeError):
    """A file changed while it was being read, so symbols and source would come from different versions."""


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    # A concurrent writer must wait rather than fail: the index is shared, and a retrieval that gives up because
    # another process is indexing would look like a missing symbol.
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.executescript(_SCHEMA)
    # The index records every path, symbol name and docstring first line in the user's tree, so it is private to the
    # user: sqlite creates it 0644 by default, which would expose a map of their code to every account on the machine.
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return conn


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_sensitive(name: str) -> bool:
    return name in SENSITIVE_NAMES or name.lower().endswith(SENSITIVE_SUFFIXES)


def _walk(root: Path, extra_ignores: Sequence[str] = ()) -> Iterable[Path]:
    """Python files under `root`, skipping ignored directories, symlinks and sensitive names."""
    ignore = IGNORED_DIRS | {p.strip("/") for p in extra_ignores}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in ignore and not d.startswith(".")]
        for name in filenames:
            if not name.endswith(".py") or _is_sensitive(name):
                continue
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            yield path


def _symbols_from_tree(tree: ast.AST, path: str) -> Tuple[List[Symbol], List[str]]:
    symbols: List[Symbol] = []
    imports: List[str] = []

    def visit(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Import):
                for alias in child.names:
                    imports.append(alias.name)
            elif isinstance(child, ast.ImportFrom):
                if child.module:
                    imports.append(child.module)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{child.name}"
                symbols.append(Symbol(path, child.name, qual, "async-function" if isinstance(child, ast.AsyncFunctionDef)
                                      else "function", child.lineno, getattr(child, "end_lineno", child.lineno),
                                      child.col_offset, (ast.get_docstring(child) or "").splitlines()[:1][0]
                                      if ast.get_docstring(child) else ""))
                visit(child, qual + ".")
            elif isinstance(child, ast.ClassDef):
                qual = f"{prefix}{child.name}"
                symbols.append(Symbol(path, child.name, qual, "class", child.lineno,
                                      getattr(child, "end_lineno", child.lineno), child.col_offset,
                                      (ast.get_docstring(child) or "").splitlines()[:1][0]
                                      if ast.get_docstring(child) else ""))
                visit(child, qual + ".")
            else:
                visit(child, prefix)

    visit(tree)
    return symbols, imports


def index_repo(root: Path, *, extra_ignores: Sequence[str] = (), force: bool = False) -> dict:
    """Index or refresh a tree. Returns counts, including what was skipped and why."""
    root = Path(root)
    idx = index_path(root)
    conn = _connect(idx)
    stats = {"indexed": 0, "unchanged": 0, "skipped": 0, "removed": 0, "errors": 0, "symbols": 0}
    seen: set = set()
    try:
        for path in _walk(root, extra_ignores):
            # The index stores POSIX-relative paths on every platform. Storing the native form meant a Windows index
            # held "pkg\\mod.py" while every caller asks for "pkg/mod.py", so the lookup missed, the re-index produced
            # the same native row, and source_of raised FileNotFoundError for a file that was right there.
            rel = path.relative_to(root).as_posix()
            seen.add(rel)
            try:
                data = path.read_bytes()
            except OSError:
                stats["skipped"] += 1
                continue
            digest = _hash(data)
            row = conn.execute("SELECT sha256 FROM file WHERE path = ?", (rel,)).fetchone()
            if row is not None and row["sha256"] == digest and not force:
                stats["unchanged"] += 1
                continue
            try:
                tree = ast.parse(data, filename=rel)
            except (SyntaxError, ValueError):
                conn.execute("INSERT OR REPLACE INTO file (path, sha256, bytes, mtime, language, parsed, note)"
                             " VALUES (?,?,?,?,?,?,?)",
                             (rel, digest, len(data), path.stat().st_mtime, "python", 0, "parse error"))
                conn.execute("DELETE FROM symbol WHERE path = ?", (rel,))
                stats["errors"] += 1
                continue
            symbols, imports = _symbols_from_tree(tree, rel)
            conn.execute("INSERT OR REPLACE INTO file (path, sha256, bytes, mtime, language, parsed, note)"
                         " VALUES (?,?,?,?,?,?,?)",
                         (rel, digest, len(data), path.stat().st_mtime, "python", 1, ""))
            conn.execute("DELETE FROM symbol WHERE path = ?", (rel,))
            conn.execute("DELETE FROM import WHERE path = ?", (rel,))
            for sym in symbols:
                conn.execute("INSERT OR REPLACE INTO symbol (path, name, qualname, kind, line, end_line, col, doc)"
                             " VALUES (?,?,?,?,?,?,?,?)",
                             (sym.path, sym.name, sym.qualname, sym.kind, sym.line, sym.end_line, sym.col, sym.doc))
            for module in sorted(set(imports)):
                conn.execute("INSERT OR IGNORE INTO import (path, module) VALUES (?,?)", (rel, module))
            stats["indexed"] += 1
            stats["symbols"] += len(symbols)
        for row in conn.execute("SELECT path FROM file").fetchall():
            if row["path"] not in seen:
                conn.execute("DELETE FROM file WHERE path = ?", (row["path"],))
                conn.execute("DELETE FROM symbol WHERE path = ?", (row["path"],))
                conn.execute("DELETE FROM import WHERE path = ?", (row["path"],))
                stats["removed"] += 1
        conn.commit()
    finally:
        conn.close()
    return stats


def _refresh_file(conn: sqlite3.Connection, root: Path, rel: str) -> Optional[str]:
    """Re-read one file and re-index it if it changed. Returns the current text, or None when it is gone."""
    rel = Path(rel).as_posix()  # the caller may hand a native path; the index speaks POSIX on every platform
    path = Path(root) / rel
    try:
        data = path.read_bytes()
    except OSError:
        conn.execute("DELETE FROM file WHERE path = ?", (rel,))
        conn.execute("DELETE FROM symbol WHERE path = ?", (rel,))
        conn.commit()
        return None
    digest = _hash(data)
    row = conn.execute("SELECT sha256 FROM file WHERE path = ?", (rel,)).fetchone()
    if row is None or row["sha256"] != digest:
        index_repo(root)  # a change anywhere is cheap to absorb and keeps one code path for re-indexing
        row = conn.execute("SELECT sha256 FROM file WHERE path = ?", (rel,)).fetchone()
        if row is None or row["sha256"] != digest:
            return None
    return data.decode("utf-8", "replace")


def definitions(root: Path, name: str, limit: int = 20) -> List[Symbol]:
    """Symbols called `name`, from a current index. The file is re-checked before its rows are trusted."""
    root = Path(root)
    conn = _connect(index_path(root))
    try:
        rows = conn.execute("SELECT * FROM symbol WHERE name = ? ORDER BY path, line LIMIT ?", (name, limit)).fetchall()
        for rel in {r["path"] for r in rows}:
            _refresh_file(conn, root, rel)
        rows = conn.execute("SELECT * FROM symbol WHERE name = ? ORDER BY path, line LIMIT ?", (name, limit)).fetchall()
    finally:
        conn.close()
    return [Symbol(r["path"], r["name"], r["qualname"], r["kind"], r["line"], r["end_line"], r["col"], r["doc"])
            for r in rows]


def symbols_in(root: Path, rel_path: str) -> List[Symbol]:
    root = Path(root)
    conn = _connect(index_path(root))
    try:
        _refresh_file(conn, root, rel_path)
        rows = conn.execute("SELECT * FROM symbol WHERE path = ? ORDER BY line", (rel_path,)).fetchall()
    finally:
        conn.close()
    return [Symbol(r["path"], r["name"], r["qualname"], r["kind"], r["line"], r["end_line"], r["col"], r["doc"])
            for r in rows]


def source_of(root: Path, rel_path: str, start: int, end: int) -> str:
    """Exact source lines `start`..`end` (1-based, inclusive) of a file, verified current first."""
    root = Path(root)
    conn = _connect(index_path(root))
    try:
        text = _refresh_file(conn, root, rel_path)
    finally:
        conn.close()
    if text is None:
        raise FileNotFoundError(rel_path)
    lines = text.splitlines()
    if start < 1 or end < start:
        raise ValueError("line range must be 1 <= start <= end")
    return "\n".join(lines[start - 1:end]) + "\n"


def definition_source(root: Path, name: str, attempts: int = 3) -> List[Tuple[Symbol, str]]:
    """Every definition of `name` with its exact source, both taken from one consistent read of each file.

    A symbol's line range and the text it is sliced from must come from the same version of the file. If the file
    changes between the index read and the source read, the pair would be torn: the range from one version, the text
    from another. Each attempt therefore reads the file once, checks its digest against the indexed one, and refuses
    to pair anything until they agree. A file that keeps changing raises `ConcurrentModification` rather than
    returning a plausible pair from mismatched versions.
    """
    root = Path(root)
    last_path = ""
    for _attempt in range(max(1, attempts)):
        pairs: List[Tuple[Symbol, str]] = []
        consistent = True
        conn = _connect(index_path(root))
        try:
            for sym in definitions(root, name):
                data = (root / sym.path).read_bytes()
                digest = _hash(data)
                row = conn.execute("SELECT sha256 FROM file WHERE path = ?", (sym.path,)).fetchone()
                if row is None or row["sha256"] != digest:
                    consistent = False
                    last_path = sym.path
                    break
                lines = data.decode("utf-8", "replace").splitlines()
                start = max(1, sym.line)
                end = min(len(lines), max(start, sym.end_line))
                pairs.append((sym, "\n".join(lines[start - 1:end]) + "\n"))
        finally:
            conn.close()
        if consistent:
            return pairs
        index_repo(root)
    raise ConcurrentModification(
        f"{last_path} changed while it was being read; refusing to pair symbols from one version with source from "
        f"another")


def importers_of(root: Path, module: str) -> List[str]:
    root = Path(root)
    conn = _connect(index_path(root))
    try:
        rows = conn.execute("SELECT path FROM import WHERE module = ? ORDER BY path", (module,)).fetchall()
    finally:
        conn.close()
    return [r["path"] for r in rows]


def stats(root: Path) -> dict:
    conn = _connect(index_path(Path(root)))
    try:
        files = conn.execute("SELECT COUNT(*) AS n FROM file").fetchone()["n"]
        symbols = conn.execute("SELECT COUNT(*) AS n FROM symbol").fetchone()["n"]
        parsed = conn.execute("SELECT COUNT(*) AS n FROM file WHERE parsed = 1").fetchone()["n"]
    finally:
        conn.close()
    return {"files": files, "parsed": parsed, "symbols": symbols, "index": str(index_path(Path(root)))}
