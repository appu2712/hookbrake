"""Versioned state format: migration, backup, and a rollback that is tested rather than assumed.

The state database has grown columns over time (post_git_hash, outcome, output_chars, and the metric columns), each added
by an `ALTER TABLE ... IF NOT EXISTS`-style check inside `StateStore._init_schema`. That works forwards but says nothing
about which version a file is, what a newer file should do, or how to get back after a bad upgrade.

This module adds the three things that were missing:

* a recorded schema version, so a file states what it is rather than being inferred from its columns,
* a backup taken before any change, with the version and time in the name,
* a migration that rolls itself back to that backup if any step fails, and a restore that is exercised by a test.

A file written by a **newer** version is never opened for writing: a downgrade is refused with the version named, because
silently running an old schema against a new file is how state gets corrupted.
"""
from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

#: The schema version this build writes. Bump it when a migration step is added.
STATE_SCHEMA_VERSION = 2


class MigrationError(RuntimeError):
    """A migration could not be completed and the file was restored from its backup."""


class NewerStateError(RuntimeError):
    """The file was written by a newer build; this build refuses to touch it."""


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def schema_version(path: Path) -> int:
    """The version the file records, 0 when it records none (a pre-versioning file), -1 when it is not a database."""
    p = Path(path)
    if not p.exists():
        return 0
    try:
        conn = _connect(p)
    except sqlite3.Error:
        return -1
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
        if not row:
            return 0
        got = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        return int(got[0]) if got else 0
    except (sqlite3.Error, ValueError):
        return 0
    finally:
        conn.close()


def backup(path: Path) -> Path:
    """Copy the database beside itself with its version and a timestamp in the name. Returns the backup path."""
    p = Path(path)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    version = schema_version(p)
    dest = p.with_name(f"{p.name}.v{version}.{stamp}.bak")
    shutil.copy2(p, dest)
    return dest


def restore(backup_path: Path, path: Path) -> None:
    """Put a backup back in place, removing any WAL siblings that would otherwise replay over it."""
    b, p = Path(backup_path), Path(path)
    if not b.exists():
        raise MigrationError(f"no backup at {b}")
    shutil.copy2(b, p)
    for suffix in ("-wal", "-shm"):
        sibling = Path(str(p) + suffix)
        if sibling.exists():
            sibling.unlink()


def _set_version(conn: sqlite3.Connection, version: int) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)", (str(version),))


def _migrate_1(conn: sqlite3.Connection) -> None:
    """Version 1: the version table itself, and nothing else. Pre-versioning files land here."""
    _set_version(conn, 1)


def _migrate_2(conn: sqlite3.Connection) -> None:
    """Version 2: a table for grants, so an authorisation can outlive the process that recorded it."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS authorization (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            granted_by TEXT NOT NULL,
            source TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT ''
        )
        """
    )
    _set_version(conn, 2)


MIGRATIONS: List[Tuple[int, Callable[[sqlite3.Connection], None]]] = [(1, _migrate_1), (2, _migrate_2)]


def migrate(path: Path, *, take_backup: bool = True) -> Dict[str, object]:
    """Bring a state file up to `STATE_SCHEMA_VERSION`, with a backup and a rollback on failure.

    Returns a record of what happened, including whether a backup was taken and what version the file was before.
    """
    p = Path(path)
    before = schema_version(p)
    if before == -1:
        raise MigrationError(f"{p} is not a readable sqlite database")
    if before > STATE_SCHEMA_VERSION:
        raise NewerStateError(
            f"{p} records schema version {before}; this build writes {STATE_SCHEMA_VERSION} and will not downgrade it")
    record: Dict[str, object] = {"path": str(p), "before": before, "after": before, "backup": None, "applied": []}
    if before == STATE_SCHEMA_VERSION:
        return record
    backup_path: Optional[Path] = None
    if take_backup and p.exists():
        backup_path = backup(p)
        record["backup"] = str(backup_path)
    conn = _connect(p)
    try:
        with conn:
            for version, step in MIGRATIONS:
                if version <= before:
                    continue
                step(conn)
                record["applied"].append(version)  # type: ignore[union-attr]
            conn.commit()
    except Exception as exc:  # noqa: BLE001 - any failure is a rollback, not a half-migrated file
        conn.close()
        if backup_path is not None:
            restore(backup_path, p)
            raise MigrationError(f"migration failed ({exc}); restored from {backup_path}") from exc
        raise MigrationError(f"migration failed ({exc}) and no backup was available") from exc
    else:
        conn.close()
    record["after"] = schema_version(p)
    return record
