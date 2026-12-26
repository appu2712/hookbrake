"""Persistence for the provenance log, in its own database beside the session state.

Separate file on purpose. The session state database is written by the retry guard, the caps and the
action log on every call, and its schema is migrated on open; a containment table added to it would
put this feature's failure mode inside another feature's migration. `provenance.db` is created on
first use, never migrated in place, and dropped by deleting one file.

The store is tolerant in the same sense the rest of the tree is: a read that fails returns nothing
rather than raising, because a hook that crashes is a hook that blocks work. What that costs is
stated rather than hidden: a store that cannot be read means no taint is known, so the gate does not
fire. `note` records that once per process so it is not silent.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .redactor import redact_secrets

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    ts REAL NOT NULL,
    channel TEXT NOT NULL,
    source TEXT NOT NULL,
    trust TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'local',
    digest TEXT NOT NULL DEFAULT '',
    chars INTEGER NOT NULL DEFAULT 0,
    values_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_entries_session ON entries (session_id, id);
CREATE INDEX IF NOT EXISTS idx_entries_digest ON entries (session_id, digest);

CREATE TABLE IF NOT EXISTS writes (
    session_id TEXT NOT NULL,
    path TEXT NOT NULL,
    entry_id INTEGER,
    trigger TEXT NOT NULL,
    ts REAL NOT NULL,
    PRIMARY KEY (session_id, path)
);

CREATE TABLE IF NOT EXISTS baseline (
    session_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (session_id, kind, value)
);

CREATE TABLE IF NOT EXISTS approvals (
    request_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    created REAL NOT NULL,
    expires REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    approved INTEGER NOT NULL DEFAULT 0,
    approved_at REAL,
    consumed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_approvals_digest ON approvals (session_id, digest, consumed);

CREATE TABLE IF NOT EXISTS verifier (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    salt TEXT NOT NULL,
    hash TEXT NOT NULL,
    created REAL NOT NULL
);
"""


def redact_value(value: Any) -> str:
    """One value as it may be written to disk: redacted, with strict rules on."""
    text = value if isinstance(value, str) else str(value)
    try:
        return redact_secrets(text, strict=True).text
    except Exception:  # noqa: BLE001 - a value the redactor cannot parse is still a value to hide
        return text


def redact_values(values: Iterable[Tuple[str, str]]) -> List[Tuple[str, str]]:
    """Every value as it may be written to disk: redacted, with strict rules on.

    The log is a record of what a session read and what it touched, and the values in it are the
    arguments of commands and the content of writes - so a secret typed on a command line, or pasted
    into a file, arrives here verbatim. This database is on disk, outlives the session and is read by
    `hookbrake provenance`, so it must not be the one place a credential is kept in the clear.

    Strict is on because the generic assignment patterns are exactly the shape a secret takes in a
    command line (`API_KEY=...`), and a redactor that misses the common case is not a redactor. The
    stored digest is computed upstream from the raw value, so taint matching and approvals still
    compare what the session actually saw.
    """
    return [(kind, redact_value(value)) for kind, value in values]


class ProvenanceStore:
    def __init__(self, home: Path, note=None):
        self.path = Path(home) / "provenance.db"
        self._note = note
        self._noted = False
        self._ready = False

    # -- plumbing -----------------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=2.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=1500")
        if not self._ready:
            conn.executescript(SCHEMA)
            self._ready = True
        return conn

    @contextlib.contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """A connection that is closed before the caller returns.

        `with sqlite3.connect(...) as conn` commits the transaction; it does not close the handle.
        Release then depends on refcounting, and on Windows a handle that is still open makes the
        database file undeletable: `TemporaryDirectory` cleanup raises WinError 32. On POSIX the
        same leak is invisible, because an open file can be unlinked. Closing here makes the
        release a property of the store rather than of the garbage collector.
        """
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            try:
                conn.close()
            except OSError:
                # Windows can refuse the close while another connection is still releasing the file. The write was
                # already committed by `with conn:`, so a close that loses the handle is not a failed command.
                pass

    def _fail(self, exc: BaseException) -> None:
        if not self._noted and self._note is not None:
            self._noted = True
            try:
                self._note(f"provenance store unavailable ({exc.__class__.__name__}); the gate cannot fire "
                           f"in this session")
            except Exception:  # noqa: BLE001
                pass

    def available(self) -> bool:
        try:
            with self._connection() as conn:
                conn.execute("SELECT 1 FROM entries LIMIT 1")
            return True
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return False

    # -- entries ------------------------------------------------------------------------------

    def add_entry(self, session_id: str, channel: str, source: str, trust: str, values: Sequence[Tuple[str, str]],
                  scope: str = "local", digest: str = "", chars: int = 0) -> int:
        try:
            safe = redact_values(values)
            with self._connection() as conn:
                cur = conn.execute(
                    "INSERT INTO entries (session_id, ts, channel, source, trust, scope, digest, chars, values_json)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (session_id, time.time(), channel, source, trust, scope, digest, chars,
                     json.dumps([[k, v] for k, v in safe])))
                return int(cur.lastrowid or 0)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return 0

    def entries(self, session_id: str, limit: int = 500) -> List[Dict[str, Any]]:
        try:
            with self._connection() as conn:
                rows = conn.execute(
                    "SELECT id, ts, channel, source, trust, scope, values_json FROM entries"
                    " WHERE session_id = ? ORDER BY id DESC LIMIT ?", (session_id, limit)).fetchall()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return []
        out = []
        for rid, ts, channel, source, trust, scope, values_json in rows:
            out.append({"id": rid, "ts": ts, "channel": channel, "source": source, "trust": trust,
                        "scope": scope, "values": json.loads(values_json or "[]")})
        return out

    def values_by_trust(self, session_id: str, trust: str) -> Dict[str, Dict[str, Any]]:
        """Every value recorded under one trust class, with the entry that carried it first."""
        found: Dict[str, Dict[str, Any]] = {}
        for entry in self.entries(session_id):
            if entry["trust"] != trust:
                continue
            for kind, value in entry["values"]:
                key = f"{kind}:{value}"
                found.setdefault(key, {"kind": kind, "value": value, "entry_id": entry["id"],
                                       "source": entry["source"], "channel": entry["channel"]})
        return found

    # -- writes and taint ---------------------------------------------------------------------

    def add_write(self, session_id: str, path: str, trigger: str, entry_id: Optional[int] = None) -> None:
        try:
            with self._connection() as conn:
                conn.execute("INSERT OR IGNORE INTO writes (session_id, path, entry_id, trigger, ts)"
                             " VALUES (?,?,?,?,?)", (session_id, path, entry_id, trigger, time.time()))
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def tainted_paths(self, session_id: str) -> Dict[str, str]:
        """path -> trigger for every path this session wrote from a non-baseline origin."""
        try:
            with self._connection() as conn:
                rows = conn.execute("SELECT path, trigger FROM writes WHERE session_id = ?",
                                    (session_id,)).fetchall()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return {}
        # A file the agent wrote from its own content is not tainted; only a write that carried a
        # non-baseline origin is (spec §5.2, and §5.5.A is what happens without this line).
        return {r[0]: r[1] for r in rows if r[1] and r[1] != "agent-write"}

    # -- baseline -----------------------------------------------------------------------------

    def baseline(self, session_id: str) -> Dict[str, set]:
        try:
            with self._connection() as conn:
                rows = conn.execute("SELECT kind, value FROM baseline WHERE session_id = ?",
                                    (session_id,)).fetchall()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return {}
        out: Dict[str, set] = {}
        for kind, value in rows:
            out.setdefault(kind, set()).add(value)
        return out

    def save_baseline(self, session_id: str, items: Iterable[Tuple[str, str]]) -> None:
        # A value column like any other: what a checkout already contained is normally paths, but the
        # column takes whatever the extractor produces, so it is redacted on the same rule as entries.
        rows = [(session_id, kind, redact_value(value)) for kind, value in items]
        if not rows:
            return
        try:
            with self._connection() as conn:
                conn.executemany("INSERT OR IGNORE INTO baseline (session_id, kind, value) VALUES (?,?,?)", rows)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def has_baseline(self, session_id: str) -> bool:
        try:
            with self._connection() as conn:
                return conn.execute("SELECT 1 FROM baseline WHERE session_id = ? LIMIT 1",
                                    (session_id,)).fetchone() is not None
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return False

    # -- approvals ----------------------------------------------------------------------------

    def create_approval(self, request_id: str, session_id: str, digest: str, expires: float, reason: str) -> None:
        # The reason names the value that made the action consequential ("X arrived from ..."), and
        # `hookbrake approve --list` prints it, so a secret that trips the gate would otherwise be kept
        # here in the clear - the same leak as an unredacted entry, one table over.
        try:
            with self._connection() as conn:
                conn.execute("INSERT OR REPLACE INTO approvals"
                             " (request_id, session_id, digest, created, expires, reason, approved, consumed)"
                             " VALUES (?,?,?,?,?,?,0,0)",
                             (request_id, session_id, digest, time.time(), expires, redact_value(reason)))
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def approval(self, request_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._connection() as conn:
                row = conn.execute("SELECT request_id, session_id, digest, created, expires, reason, approved,"
                                   " approved_at, consumed FROM approvals WHERE request_id = ?",
                                   (request_id,)).fetchone()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return None
        if not row:
            return None
        keys = ("request_id", "session_id", "digest", "created", "expires", "reason", "approved",
                "approved_at", "consumed")
        return dict(zip(keys, row))

    def pending(self, session_id: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT request_id, session_id, digest, created, expires, reason, approved, approved_at, consumed" \
              " FROM approvals WHERE consumed = 0"
        args: Tuple[Any, ...] = ()
        if session_id:
            sql += " AND session_id = ?"
            args = (session_id,)
        try:
            with self._connection() as conn:
                rows = conn.execute(sql + " ORDER BY created DESC LIMIT 50", args).fetchall()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return []
        keys = ("request_id", "session_id", "digest", "created", "expires", "reason", "approved",
                "approved_at", "consumed")
        return [dict(zip(keys, r)) for r in rows]

    def mark_approved(self, request_id: str) -> bool:
        try:
            with self._connection() as conn:
                cur = conn.execute("UPDATE approvals SET approved = 1, approved_at = ?"
                                   " WHERE request_id = ? AND consumed = 0", (time.time(), request_id))
                return cur.rowcount == 1
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return False

    def consume(self, session_id: str, digest: str) -> Optional[str]:
        """Consume one approved, unexpired approval for this exact action. Single use, atomically."""
        try:
            with self._connection() as conn:
                row = conn.execute(
                    "SELECT request_id FROM approvals WHERE session_id = ? AND digest = ? AND approved = 1"
                    " AND consumed = 0 AND expires > ? ORDER BY created ASC LIMIT 1",
                    (session_id, digest, time.time())).fetchone()
                if not row:
                    return None
                cur = conn.execute("UPDATE approvals SET consumed = 1 WHERE request_id = ? AND consumed = 0",
                                   (row[0],))
                if cur.rowcount != 1:
                    return None
                return str(row[0])
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return None

    # -- the passphrase verifier (the fallback approval channel, see the spec §7.1) -----------

    def get_verifier(self) -> Optional[Tuple[str, str]]:
        try:
            with self._connection() as conn:
                row = conn.execute("SELECT salt, hash FROM verifier WHERE id = 1").fetchone()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return None
        return (row[0], row[1]) if row else None

    def set_verifier(self, salt: str, hashed: str) -> None:
        with self._connection() as conn:
            conn.execute("INSERT OR REPLACE INTO verifier (id, salt, hash, created) VALUES (1,?,?,?)",
                         (salt, hashed, time.time()))
