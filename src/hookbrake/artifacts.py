"""Indexed artifact retrieval: bounded views of a stored output, with integrity and session isolation.

The pointer plus `hookbrake retrieve <handle>` recovers a whole log. That is the right answer when the whole log is
what the agent needs, and the wrong one when it needs one failed assertion out of forty thousand lines. This module
keeps an index beside the artifact so a bounded view can be served without re-reading or re-injecting everything.

Stored per artifact: handle, path, content hash, byte length, session identity, workspace identity, command identity,
creation time, the parser that indexed it and its version. Stored per diagnostic event: identity, status, kind, code,
source location, expected and actual values, and the byte range it occupies in the artifact, which is what makes a
bounded retrieval exact rather than approximate.

Integrity is checked, not assumed: the artifact's bytes are hashed on retrieval and compared with the recorded hash, so
a substituted or truncated file is refused rather than served. Retrieval is scoped to the session that produced the
artifact unless the caller explicitly asks for another session's, which keeps one agent's output out of another's
context.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Dict, List
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple
from .owneronly import restrict_to_owner

PARSER_VERSION = "hb-parsers-1"
DEFAULT_CONTEXT_LINES = 3
MAX_RETRIEVED_CHARS = 200_000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS artifact (
    handle TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    session TEXT NOT NULL DEFAULT '',
    workspace TEXT NOT NULL DEFAULT '',
    command TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    parser TEXT NOT NULL DEFAULT '',
    parser_version TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS event (
    handle TEXT NOT NULL,
    idx INTEGER NOT NULL,
    identity TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    code TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    line INTEGER NOT NULL DEFAULT 0,
    col INTEGER NOT NULL DEFAULT 0,
    expected TEXT NOT NULL DEFAULT '',
    actual TEXT NOT NULL DEFAULT '',
    byte_start INTEGER NOT NULL DEFAULT 0,
    byte_end INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (handle, idx)
);
CREATE INDEX IF NOT EXISTS event_identity ON event(handle, identity);
CREATE INDEX IF NOT EXISTS event_status ON event(handle, status);
"""


class ArtifactError(ValueError):
    """The artifact cannot be served: missing, changed, or belonging to another session."""


@dataclass
class ArtifactMeta:
    handle: str
    path: str
    sha256: str
    bytes: int
    session: str
    workspace: str
    command: str
    created: float
    parser: str
    parser_version: str


def index_path(artifacts_dir: Path) -> Path:
    """The index lives beside the artifacts directory, not inside it.

    The artifacts directory holds stored outputs and nothing else: callers enumerate it (the recovery-id command, the
    redaction tests, retention), and an index file appearing in that listing would be a foreign object in a directory
    whose contract is "one .log per stored output".
    """
    artifacts = Path(artifacts_dir)
    return artifacts.parent / "artifact-index.sqlite3"


def _connect(artifacts_dir: Path) -> sqlite3.Connection:
    artifacts_dir = Path(artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(index_path(artifacts_dir)))
    restrict_to_owner(index_path(artifacts_dir))
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def prune(artifacts_dir: Path, *, keep_days: float = 0.0, keep_bytes: int = 0, dry_run: bool = True,
          now: float = 0.0) -> Dict[str, Any]:
    """Delete stored outputs past an age or a total size, and keep the index honest (HB-10).

    Nothing deletes artifacts automatically: an artifact is the only way to recover what a digest replaced, and a
    retention policy that runs behind the user's back is a policy they cannot see. This is the explicit route -
    `hookbrake artifact prune` - and it is a dry run unless `--apply` is passed.

    Two bounds, either or both: `keep_days` removes artifacts older than that many days, `keep_bytes` removes the
    oldest until the directory is under that many bytes. Index rows for deleted files go with them, and rows whose
    file is already gone are removed too, so the index cannot grow a tail of pointers to nothing.
    """
    artifacts_dir = Path(artifacts_dir)
    now = now or time.time()
    removed: List[Dict[str, Any]] = []
    missing: List[str] = []
    freed = 0
    rows = []
    try:
        with _connect(artifacts_dir) as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT handle, path, bytes, created FROM artifact ORDER BY created ASC").fetchall()]
    except Exception:  # noqa: BLE001 - no index is not an error for a prune
        rows = []

    def _drop(handle: str, path: str, size: int) -> None:
        nonlocal freed
        target = Path(path)
        try:
            if target.exists():
                if not dry_run:
                    target.unlink()
                freed += size
                removed.append({"handle": handle, "path": str(target), "bytes": size})
        except OSError:
            return
        if not dry_run:
            try:
                with _connect(artifacts_dir) as conn:
                    conn.execute("DELETE FROM artifact WHERE handle = ?", (handle,))
                    conn.execute("DELETE FROM event WHERE handle = ?", (handle,))
            except Exception:  # noqa: BLE001
                pass

    for row in rows:
        if not Path(row["path"]).exists():
            missing.append(row["handle"])
            if not dry_run:
                try:
                    with _connect(artifacts_dir) as conn:
                        conn.execute("DELETE FROM artifact WHERE handle = ?", (row["handle"],))
                        conn.execute("DELETE FROM event WHERE handle = ?", (row["handle"],))
                except Exception:  # noqa: BLE001
                    pass
            continue
        if keep_days and now - float(row["created"] or 0) > keep_days * 86400:
            _drop(row["handle"], row["path"], int(row["bytes"] or 0))

    if keep_bytes:
        total = 0
        alive = []
        for row in rows:
            if any(r["handle"] == row["handle"] for r in removed):
                continue
            if not Path(row["path"]).exists():
                continue
            alive.append(row)
            total += int(row["bytes"] or 0)
        for row in alive:
            if total <= keep_bytes:
                break
            _drop(row["handle"], row["path"], int(row["bytes"] or 0))
            total -= int(row["bytes"] or 0)

    return {"dry_run": dry_run, "removed": removed, "freed_bytes": freed,
            "orphaned_index_rows": missing, "kept": len(rows) - len(removed) - len(missing)}


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def recorded_session(artifacts_dir: Path, handle: str) -> str:
    """The session an artifact was indexed under, or "" when the index has no row for it."""
    try:
        conn = _connect(artifacts_dir)
    except Exception:  # noqa: BLE001 - no index means nothing to compare
        return ""
    try:
        row = conn.execute("SELECT session FROM artifact WHERE handle = ?", (handle,)).fetchone()
        return (row[0] or "") if row else ""
    except Exception:  # noqa: BLE001
        return ""
    finally:
        conn.close()


def set_session(artifacts_dir: Path, handle: str, session_id: str) -> None:
    """Record which session produced an artifact, after the fact.

    The compactor writes the file and indexes it without knowing the session, so the row was created with an
    empty session column - and an empty column makes the cross-session check vacuous, because it only fires
    when the stored session is non-empty. The caller that knows the session fills it in here.
    """
    if not handle or not session_id:
        return
    conn = _connect(artifacts_dir)
    try:
        conn.execute("UPDATE artifact SET session = ? WHERE handle = ? AND (session IS NULL OR session = '')",
                     (session_id, handle))
        conn.commit()
    finally:
        conn.close()


def index_artifact(artifacts_dir: Path, handle: str, path: Path, text: str, *, session_id: str = "",
                   workspace: str = "", command: str = "", events: Sequence = (),
                   parser: str = "", parser_version: str = PARSER_VERSION) -> None:
    """Record an artifact and its diagnostic events. Idempotent per handle; failures are the caller's to ignore."""
    conn = _connect(artifacts_dir)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO artifact (handle, path, sha256, bytes, session, workspace, command, created,"
            " parser, parser_version) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (handle, str(path), content_hash(text), len(text.encode("utf-8", "replace")), session_id, workspace,
             command, time.time(), parser, parser_version))
        conn.execute("DELETE FROM event WHERE handle = ?", (handle,))
        cursor = 0
        for idx, ev in enumerate(events):
            start = text.find(ev.identity) if ev.identity else -1
            if start < 0:
                start = cursor
            end = min(len(text), start + max(1, len(ev.message or "")))
            cursor = end
            conn.execute(
                "INSERT INTO event (handle, idx, identity, status, kind, code, path, line, col, expected, actual,"
                " byte_start, byte_end) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (handle, idx, ev.identity, ev.status, ev.kind, ev.code, ev.location.path, ev.location.line,
                 ev.location.column, ev.expected or "", ev.actual or "", start, end))
        conn.commit()
    finally:
        conn.close()


def _handle_keys(handle: str) -> List[str]:
    """The index keys a handle may be stored under, canonical form first.

    The spelling rule is `retrieval.canonical_handle`, the same one the reader uses; the older spellings are tried
    afterwards so a row written before this existed still resolves. One rule for "which artifact is this", with the
    legacy spellings as data rather than as a second rule.
    """
    from .retrieval import HandleError, canonical_handle
    try:
        canon = canonical_handle(handle)
    except HandleError:
        return [handle]
    keys = [canon]
    for extra in (canon[len("hb-"):], canon + ".log", handle.strip()):
        if extra and extra not in keys:
            keys.append(extra)
    return keys


def meta(artifacts_dir: Path, handle: str) -> Optional[ArtifactMeta]:
    keys = _handle_keys(handle)
    conn = _connect(artifacts_dir)
    try:
        row = conn.execute("SELECT * FROM artifact WHERE handle IN (%s)" % ",".join("?" * len(keys)),
                           keys).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return ArtifactMeta(row["handle"], row["path"], row["sha256"], row["bytes"], row["session"], row["workspace"],
                        row["command"], row["created"], row["parser"], row["parser_version"])


def _read_verified(artifacts_dir: Path, handle: str, *, session_id: Optional[str] = None,
                   allow_cross_session: bool = False) -> Tuple[ArtifactMeta, str]:
    m = meta(artifacts_dir, handle)
    if m is None:
        raise ArtifactError(f"no indexed artifact for handle '{handle}'")
    if session_id is not None and not allow_cross_session:
        if not m.session:
            # A caller that asked for a session's artifact, against one that records no session, is exactly the
            # case where the check matters: answering with the file would make the flag do nothing where the
            # session is unknown. The message says what is true rather than borrowing the foreign-session one.
            raise ArtifactError(
                f"artifact '{handle}' has no session recorded, so it cannot be matched to '{session_id}'; "
                f"pass --allow-cross-session to read it anyway")
        if m.session != session_id:
            raise ArtifactError(
                f"artifact '{handle}' belongs to a different session; pass --allow-cross-session if that is intended")
    path = Path(m.path)
    # The stored path is data, not authority: an index row that points outside the artifact store (or at a symlink
    # leading out of it) would turn retrieval into an arbitrary file read. Resolve first, then require containment.
    root = Path(artifacts_dir).resolve()
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ArtifactError(f"artifact '{handle}' cannot be read: {exc.__class__.__name__}") from exc
    if resolved != root and root not in resolved.parents:
        raise ArtifactError(
            f"artifact '{handle}' resolves outside the artifact store; refusing to serve it")
    try:
        data = resolved.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ArtifactError(f"artifact '{handle}' cannot be read: {exc.__class__.__name__}") from exc
    if content_hash(data) != m.sha256:
        raise ArtifactError(
            f"artifact '{handle}' does not match its recorded hash; refusing to serve a changed artifact")
    return m, data


def events_of(artifacts_dir: Path, handle: str, *, errors_only: bool = False) -> List[sqlite3.Row]:
    m = meta(artifacts_dir, handle)          # resolve the spelling once, through the same rule the reader uses
    stored = m.handle if m is not None else handle
    conn = _connect(artifacts_dir)
    try:
        query = "SELECT * FROM event WHERE handle = ?"
        params: List = [stored]
        if errors_only:
            query += " AND status IN ('error','fail')"
        return list(conn.execute(query + " ORDER BY idx", params))
    finally:
        conn.close()


def _clip(text: str) -> str:
    if len(text) <= MAX_RETRIEVED_CHARS:
        return text
    return text[:MAX_RETRIEVED_CHARS] + f"\n[hookbrake: retrieval clipped at {MAX_RETRIEVED_CHARS:,} chars]"


def _read_from_any_dir(artifacts_dir: Path, handle: str, *, session_id: Optional[str],
                       allow_cross_session: bool) -> Tuple[Path, str]:
    """Read the artifact from the configured directory, or from a per-user fallback that saved it instead.

    A sandbox can make the configured directory unwritable, and then the full output is saved to a fallback location
    (compactor._write_artifact_with_fallback). The handle has to keep working there, so the read side looks in the
    same places the write side writes, in the same order. Returns the directory that actually held it, so the event
    index is read from the same place.
    """
    from .retrieval import search_dirs

    dirs: List[Path] = search_dirs(artifacts_dir)
    first: Optional[ArtifactError] = None
    for directory in dirs:
        try:
            _m, data = _read_verified(directory, handle, session_id=session_id,
                                      allow_cross_session=allow_cross_session)
            return directory, data
        except ArtifactError as exc:
            if first is None:
                first = exc
        except OSError as exc:
            # A directory that cannot even be created (a sandbox that forbids it, or a path under a file) is a
            # directory with no artifact in it, not a crash: keep looking where the writer could have written.
            if first is None:
                first = ArtifactError(f"artifact directory {directory} is unusable: {exc}")
    raise first if first is not None else ArtifactError(f"artifact '{handle}' not found")


def retrieve(artifacts_dir: Path, handle: str, *, mode: str = "full", session_id: Optional[str] = None,
             allow_cross_session: bool = False, event_id: Optional[str] = None, test_id: Optional[str] = None,
             query: Optional[str] = None, lines: Optional[Tuple[int, int]] = None,
             context: int = DEFAULT_CONTEXT_LINES) -> str:
    """A bounded view of the artifact. `full` is the byte-exact original, and every other mode is a slice of it."""
    artifacts_dir, data = _read_from_any_dir(artifacts_dir, handle, session_id=session_id,
                                             allow_cross_session=allow_cross_session)
    if mode == "full":
        return _clip(data)
    rows = events_of(artifacts_dir, handle, errors_only=(mode == "errors"))
    if mode == "errors":
        if not rows:
            return f"[hookbrake: no failing events indexed for '{handle}']"
        return _clip("\n".join(_event_line(r) for r in rows))
    if mode == "event":
        picked = [r for r in rows if r["identity"] == event_id]
        if not picked:
            return f"[hookbrake: no event '{event_id}' in '{handle}']"
        return _clip("\n".join(_event_block(data, r, context) for r in picked))
    if mode == "test":
        picked = [r for r in rows if test_id and test_id in (r["identity"] or "")]
        if not picked:
            return f"[hookbrake: no event for test '{test_id}' in '{handle}']"
        return _clip("\n".join(_event_block(data, r, context) for r in picked))
    if mode == "search":
        needle = (query or "").lower()
        hits = [i for i, line in enumerate(data.splitlines(), 1) if needle and needle in line.lower()]
        if not hits:
            return f"[hookbrake: no line matches {query!r} in '{handle}']"
        return _clip("\n".join(f"{i}: {data.splitlines()[i - 1]}" for i in hits[:200]))
    if mode == "lines":
        if lines is None:
            raise ArtifactError("lines mode needs a range")
        start, end = lines
        all_lines = data.splitlines()
        picked = all_lines[max(0, start - 1):max(0, end)]
        return _clip("\n".join(picked))
    raise ArtifactError(f"unknown retrieval mode '{mode}'")


def _event_line(row: sqlite3.Row) -> str:
    loc = row["path"] + (f":{row['line']}" if row["line"] else "")
    vals = ""
    if row["expected"] or row["actual"]:
        vals = f" (expected {row['expected']!r}, actual {row['actual']!r})"
    return f"{row['status']} {row['identity'] or loc}{vals}" + (f" @{loc}" if loc else "")


def _event_block(data: str, row: sqlite3.Row, context: int) -> str:
    """The event line plus the artifact's own lines around the place the tool pointed at.

    The anchor is the source location when the artifact contains it, because that is the line the agent acts on; the
    recorded byte range is the fallback for tools that print no location. The window is taken by line index so it is
    the same size whatever the byte offsets are.
    """
    anchor = -1
    if row["path"] and row["line"]:
        anchor = data.find(f"{row['path']}:{row['line']}")
    if anchor < 0:
        anchor = int(row["byte_start"])
    lines = data.splitlines()
    anchor_line = data.count("\n", 0, anchor)
    first = max(0, anchor_line - context)
    last = min(len(lines), anchor_line + context + 1)
    window = (["..."] if first > 0 else []) + lines[first:last] + (["..."] if last < len(lines) else [])
    return _event_line(row) + "\n" + "\n".join(window)


def stats(artifacts_dir: Path, handle: str) -> dict:
    """What a retrieval of this artifact would cost, so a caller can decide before asking for it."""
    m = meta(artifacts_dir, handle)
    if m is None:
        raise ArtifactError(f"no indexed artifact for handle '{handle}'")
    rows = events_of(artifacts_dir, handle)
    failing = [r for r in rows if r["status"] in ("error", "fail")]
    return {
        "handle": m.handle,
        "bytes": m.bytes,
        "events": len(rows),
        "failing": len(failing),
        "parser": m.parser,
        "parser_version": m.parser_version,
        "created": m.created,
    }
