"""Stable retrieve handles for trimmed tool output (store-then-lossy, with byte-exact recovery).

Every compacted output keeps its full text on disk in the artifacts directory, named after the content
hash (see compactor._write_artifact). That makes the handle stable and free: it is the file name with an
`hb-` prefix. A model that sees an elision line can get the original back byte-for-byte with
`hookbrake retrieve <handle>` or the advisory MCP tool `hookbrake_retrieve`, instead of guessing at file
paths, re-running the command or asking for the whole output again.

Nothing here trusts a handle: it must match the handle shape, resolve to a regular file (never a symlink)
inside one of the store directories, and be readable.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Iterable, List, Optional

HANDLE_PREFIX = "hb-"
HANDLE_RE = re.compile(r"^(?:hb-)?([0-9a-f]{8,64})(?:\.log)?$")


class HandleError(ValueError):
    """The text is not a handle HookBrake could have issued."""


def handle_for_path(path: Path) -> str:
    """Handle for a stored output file. The file name is the content hash, so the handle is stable."""
    return HANDLE_PREFIX + Path(path).stem


def canonical_handle(handle: str) -> str:
    """The one spelling of a handle: `hb-<hex>`, as a compacted output prints it.

    Every caller that needs to know "which artifact is this" asks this function. `resolve` below and
    `artifacts.meta` used to answer that question with two different rules - one accepted `hb-<hex>`, `<hex>` and
    `hb-<hex>.log`, the other matched the stored string exactly - so a handle could name a file for reading and no
    artifact for indexing.
    """
    return HANDLE_PREFIX + normalize_handle(handle)


def normalize_handle(handle: str) -> str:
    """Return the bare hex id for a handle, or raise HandleError."""
    m = HANDLE_RE.match((handle or "").strip().lower())
    if not m:
        raise HandleError(
            f"not a hookbrake handle: {handle!r} (expected hb-<hex>, as printed by a compacted output)"
        )
    return m.group(1)


def resolve(handle: str, dirs: Iterable[Path]) -> Optional[Path]:
    """Find the stored file for a handle, or None. Never returns a symlink or a path outside a store dir."""
    hexid = normalize_handle(handle)
    for directory in dirs:
        cand = Path(directory) / f"{hexid}.log"
        try:
            st = os.lstat(str(cand))
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        try:
            if Path(cand).resolve().parent != Path(directory).resolve():
                continue
        except OSError:
            continue
        return cand
    return None


DEFAULT_LIMIT_CHARS = 20000
# A window larger than this is a whole-log export wearing a window's clothes: the caller must say --full, which is the
# operator path and says what it does. The cap is on the request, so a typo cannot turn into a 50 MB read.
MAX_LIMIT_CHARS = 200000


def read_window(handle: str, dirs: Iterable[Path], offset: int = 0, limit: int = DEFAULT_LIMIT_CHARS):
    """A bounded window of the stored text: (text, total_chars, next_offset or None), or None when unknown.

    The model-facing default. A whole raw log in the model's context is the cost the compaction existed to avoid, so
    the window is bounded, the total is always reported, and the continuation is exact: `offset + len(text)` reads
    the next window with nothing skipped or repeated.
    """
    if offset < 0 or limit <= 0:
        raise HandleError(f"invalid window: offset={offset}, limit={limit}")
    if limit > MAX_LIMIT_CHARS:
        raise HandleError(
            f"window too large: limit={limit:,} (maximum {MAX_LIMIT_CHARS:,}). Use --full for the whole output, or a "
            "smaller --limit with --offset to page through it.")
    full = read(handle, dirs)
    if full is None:
        return None
    total = len(full)
    window = full[offset:offset + limit]
    nxt = offset + len(window)
    return window, total, (nxt if nxt < total else None)


def read(handle: str, dirs: Iterable[Path]) -> Optional[str]:
    """Full stored text for a handle, or None when it is unknown or unreadable."""
    path = resolve(handle, dirs)
    if path is None:
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def search_dirs(artifacts_dir: Path) -> List[Path]:
    """Directories searched for a handle: the configured store, then the workspace fallback store if one exists.

    The fallback store is where a sandboxed wrapper writes when the configured home is read-only (see
    config.fallback_state_dir). Without it here, the pointer a compacted output prints would name a handle that the
    retrieval command could not open in the same workspace - the output would be unrecoverable, which is worse than
    not compacting at all.
    """
    dirs = [Path(artifacts_dir)]
    try:
        from .config import fallback_state_dir

        base = fallback_state_dir()
        alt = (base / "artifacts") if base is not None else None
        if alt is not None and alt.is_dir() and alt not in dirs:
            dirs.append(alt)
    except Exception:  # noqa: BLE001 - retrieval must not fail because a fallback could not be resolved
        pass
    return dirs
