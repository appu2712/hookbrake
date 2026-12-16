"""Versioned state format: migration, backup, and a rollback that is tested rather than assumed.

The state database has grown columns over time (post_git_hash, outcome, output_chars, and the metric columns), each added
by an `ALTER TABLE ... IF NOT EXISTS`-style check inside `StateStore._init_schema`. That works forwards but says nothing
about which version a file is, what a newer file should do, or how to get back after a bad upgrade.

This module adds the three things that were missing:

* a recorded schema version, so a file states what it is rather than being inferred from its columns,
* a backup taken before any change, with the version and time in the name,
* a transactional migration that rolls back if any step fails, and a restore that is exercised by a test.

A file written by a **newer** version is never opened for writing: a downgrade is refused with the version named, because
silently running an old schema against a new file is how state gets corrupted.
"""
from __future__ import annotations

import os
import tempfile
from contextlib import closing
import sqlite3
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

#: The schema version this build writes. Bump it when a migration step is added.
STATE_SCHEMA_VERSION = 2


class MigrationError(RuntimeError):
    """A migration or operator restore could not be completed safely."""


class NewerStateError(RuntimeError):
    """The file was written by a newer build; this build refuses to touch it."""


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _schema_version(conn: sqlite3.Connection) -> int:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
        return 0
    got = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    return int(got[0]) if got else 0


def _read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5.0)


def schema_version(path: Path) -> int:
    """Recorded version; 0 for missing or legacy, -1 for unreadable/malformed."""
    p = Path(path)
    if not p.exists():
        return 0
    try:
        with closing(_read_only(p)) as conn:
            return _schema_version(conn)
    except (sqlite3.Error, ValueError):
        return -1


def _snapshot(path: Path, directory: Path, prefix: str, suffix: str) -> Path:
    fd, name = tempfile.mkstemp(dir=directory, prefix=prefix, suffix=suffix)
    os.close(fd)
    dest = Path(name)
    try:
        with closing(_read_only(path)) as source, closing(_connect(dest)) as target:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise MigrationError('snapshot integrity check failed')
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return dest


def backup(path: Path) -> Path:
    """Create a private SQLite snapshot, including committed WAL rows."""
    p = Path(path)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    return _snapshot(p, p.parent, f'{p.name}.v{schema_version(p)}.{stamp}.', '.bak')


def restore(backup_path: Path, path: Path) -> None:
    """Operator-only restore into an offline destination; refuse extant WAL sidecars."""
    b, p = Path(backup_path), Path(path)
    if not b.is_file() or b.resolve() == p.resolve():
        raise MigrationError('missing or invalid restore source')
    if any(os.path.lexists(str(p) + suffix) for suffix in ('-wal', '-shm', '-journal')):
        raise MigrationError('stop all writers; preserve sidecars and restore to a separate scratch path')
    scratch = _snapshot(b, p.parent, '.state-restore-', '.tmp')
    try:
        os.replace(scratch, p)
    finally:
        scratch.unlink(missing_ok=True)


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
    """Upgrade in a SQLite transaction. Failure rolls back without replacing the active file."""
    p = Path(path)
    before = schema_version(p)
    if before < 0:
        raise MigrationError('unreadable state or malformed version')
    if before > STATE_SCHEMA_VERSION:
        raise NewerStateError(f'state version {before} exceeds supported version {STATE_SCHEMA_VERSION}')
    record = dict(path=str(p), before=before, after=before, backup=None, applied=[])
    if before == STATE_SCHEMA_VERSION:
        return record
    existed = p.exists() and p.stat().st_size > 0
    with closing(_connect(p)) as conn:
        conn.execute('BEGIN IMMEDIATE')
        try:
            before = _schema_version(conn)  # re-check while owning the writer lock
            if before > STATE_SCHEMA_VERSION:
                raise NewerStateError(f'state version {before} exceeds supported version {STATE_SCHEMA_VERSION}')
            record.update(before=before, after=before)
            if before < STATE_SCHEMA_VERSION and take_backup and existed:
                record['backup'] = str(backup(p))
            for version, step in MIGRATIONS:
                if version > before:
                    step(conn)
                    record['applied'].append(version)
            conn.commit()
        except NewerStateError:
            conn.rollback()
            raise
        except Exception as exc:
            conn.rollback()
            raise MigrationError(f'migration rolled back; snapshot retained: {bool(record["backup"])}') from exc
    record['after'] = schema_version(p)
    return record
