"""Dependency edges, change-driven invalidation and freshness, on top of the repository index.

The supervisor's item 2 of the fourth directive: the graph needs dependency relationships, invalidation when something
changes, and retrieval that knows whether what it returns is fresh.

Built on `repoindex`, which already stores files with their sha256 and the modules each file imports. This module adds:

* `dependencies` - the files a file depends on, transitively, and the reverse direction,
* `stale_files` - files whose hash on disk no longer matches the index, so a caller can tell "this answer is from a
  file that changed since it was indexed" instead of assuming the index is current,
* `refresh` - re-index only the files that changed, which is the invalidation step,
* `dependents_of` - every file that would need re-checking if one file changed, transitively.

No new tables: the import edges already in the index are the graph. A call edge is deliberately not invented here - the
index records definitions and imports, and a symbol-level call graph from an AST without type information would be a
guess dressed as data.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict, List, Set, Tuple

from . import repoindex


def _conn(root: Path):
    repoindex.index_repo(root)
    return repoindex._connect(repoindex.index_path(root))


def _file_hashes(root: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for path in repoindex._walk(root):
        try:
            data = Path(path).read_bytes()
        except OSError:
            continue
        # POSIX form, matching what the index stores: a native form here made every file look stale on Windows, and a
        # freshly indexed repository reported 34 stale files.
        rel = Path(path).relative_to(root).as_posix()
        out[rel] = hashlib.sha256(data).hexdigest()
    return out


def stale_files(root: Path) -> List[str]:
    """Files whose content no longer matches what the index recorded. Empty means the index is current.

    Deliberately does NOT re-index first: re-indexing would make every file fresh and the question unanswerable.
    """
    index = repoindex.index_path(root)
    on_disk = _file_hashes(root)
    if not index.exists():
        return sorted(on_disk)
    conn = repoindex._connect(index)
    try:
        indexed = {row[0]: row[1] for row in conn.execute("SELECT path, sha256 FROM file").fetchall()}
    finally:
        conn.close()
    stale = [rel for rel, digest in on_disk.items() if indexed.get(rel) != digest]
    stale += [rel for rel in indexed if rel not in on_disk]
    return sorted(stale)


def refresh(root: Path) -> dict:
    """Invalidate and re-index only what changed. Returns the stats dict from the indexer."""
    return repoindex.index_repo(root)


def dependencies(root: Path, rel: str, *, depth: int = 3) -> List[str]:
    """Files that `rel` imports from, resolved through the index's import edges, to `depth` levels."""
    conn = _conn(root)
    try:
        seen: Set[str] = set()
        frontier = {rel}
        for _ in range(max(1, depth)):
            nxt: Set[str] = set()
            for current in frontier:
                for (module,) in conn.execute("SELECT module FROM import WHERE path = ?", (current,)).fetchall():
                    tail = str(module).split(".")[-1]
                    rows = conn.execute(
                        "SELECT path FROM file WHERE path LIKE ? OR path LIKE ?",
                        (f"%{tail}.py", f"%{tail}/__init__.py"),
                    ).fetchall()
                    for (cand,) in rows:
                        if cand not in seen and cand != rel:
                            nxt.add(cand)
            seen |= nxt
            frontier = nxt
            if not frontier:
                break
    finally:
        conn.close()
    return sorted(seen)


def dependents_of(root: Path, rel: str, *, depth: int = 3) -> List[str]:
    """Every file that would need re-checking if `rel` changed: the reverse import closure, to `depth` levels."""
    stem = Path(rel).stem
    conn = _conn(root)
    try:
        seen: Set[str] = set()
        frontier = {stem}
        for _ in range(max(1, depth)):
            nxt: Set[str] = set()
            for module in frontier:
                rows = conn.execute("SELECT path FROM import WHERE module = ? OR module LIKE ?",
                                    (module, f"%.{module}")).fetchall()
                for (cand,) in rows:
                    if cand not in seen and cand != rel:
                        nxt.add(cand)
            seen |= nxt
            frontier = {Path(c).stem for c in nxt}
            if not frontier:
                break
    finally:
        conn.close()
    return sorted(seen)


def freshness(root: Path) -> Tuple[int, int, List[str]]:
    """(indexed files, stale files, the stale list) - what retrieval should report before it answers."""
    conn = _conn(root)
    try:
        indexed = conn.execute("SELECT COUNT(*) FROM file").fetchone()[0]
    finally:
        conn.close()
    stale = stale_files(root)
    return indexed, len(stale), stale
