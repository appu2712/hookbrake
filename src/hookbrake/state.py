"""SQLite session state store and fast git working-tree digest."""

from __future__ import annotations

import hashlib
import uuid
import random
import os
import sqlite3
import sys
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from .owneronly import restrict_to_owner
from typing import Any, Callable, Dict, Iterator, List, TypeVar

T = TypeVar("T")


@dataclass
class CallRecord:
    session_id: str
    ts: float
    tool_name: str
    args_hash: str
    git_hash: str
    output_hash: str
    is_error: bool
    target_key: str
    post_git_hash: str = ""  # fingerprint taken after the call finished; empty when the post phase never ran
    outcome: str = "unknown"  # "success" or "failure" only when the exit status was actually observed; else "unknown"


def stable_output_hash(text: str) -> str:
    """Content hash for a tool result, comparable across processes.

    Python's built-in hash() is salted per process, so two hook invocations never agree on it; the retry
    check compares one call's result with the next, so this has to be a real digest.
    """
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def _find_git_root(start: Path) -> Path | None:
    cur = start.resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _read_git_head_fast(git_root: Path) -> str:
    """Read HEAD commit hash directly from .git/HEAD without spawning git rev-parse when possible."""
    git_dir = git_root / ".git"
    if not git_dir.is_dir():
        return ""
    head_file = git_dir / "HEAD"
    if not head_file.is_file():
        return ""
    try:
        content = head_file.read_text(encoding="utf-8", errors="replace").strip()
        if content.startswith("ref: "):
            ref_path = git_dir / content[5:].strip()
            if ref_path.is_file():
                return ref_path.read_text(encoding="utf-8", errors="replace").strip()[:12]
            return content
        return content[:12]
    except OSError:
        return ""


# Tools such as pytest rewrite these on every run. When a repo does not ignore them (untracked) or even committed them
# (tracked, shown as modified), they change each time, which would make an unchanged project look "changed" and hide a retry loop. They are left out
# of the fingerprint. Any other file, tracked or untracked, still counts, so creating or editing real source resets the loop count.
_GENERATED_DIRS = frozenset({
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis", ".tox", ".nox", "htmlcov",
    ".ipynb_checkpoints", ".eggs",
})
_GENERATED_FILES = frozenset({".coverage", ".DS_Store", "Thumbs.db"})
_CONTENT_HASH_MAX = 1_000_000  # bytes; larger changed files fall back to mtime and size
_GENERATED_SUFFIXES = (".pyc", ".pyo")


def _is_generated_artifact(rel_path: str) -> bool:
    parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
    if not parts:
        return False
    name = parts[-1]
    if name in _GENERATED_FILES or name.endswith(_GENERATED_SUFFIXES) or name.startswith(".coverage."):
        return True
    return any(part in _GENERATED_DIRS or part.endswith(".egg-info") for part in parts[:-1]) or parts[-1] in _GENERATED_DIRS


def _unknown_state() -> str:
    """A fingerprint that never equals another one. Used when the worktree state cannot be read (not a git repo, no
    cwd, git timeout or failure), so the retry check cannot claim "zero workspace changes" without evidence."""
    return "unknown-" + uuid.uuid4().hex[:12]


_FS_SKIP_DIRS = _GENERATED_DIRS | {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "target", ".cache"}
_FS_MAX_FILES = 5000
_FS_MAX_CONTENT_BYTES = 20_000_000
_FS_FILE_CONTENT_MAX = 256_000
_FS_TIME_BUDGET_S = 1.0


def _fs_fingerprint(root: Path) -> str:
    """Bounded fingerprint for a directory that is not a git repo: relative path, size, mtime and (for small files)
    content, skipping generated artifacts and dependency directories. Any failure or exceeded cap (too many files, too
    many bytes, out of time) returns an unknown state, never a constant, so the retry check cannot claim "unchanged"
    without evidence."""
    try:
        deadline = time.monotonic() + _FS_TIME_BUDGET_S
        h = hashlib.sha256(b"fs")
        files = 0
        content_bytes = 0
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in _FS_SKIP_DIRS and not d.endswith(".egg-info"))
            for name in sorted(filenames):
                fp = Path(dirpath) / name
                rel = fp.relative_to(root).as_posix()
                if _is_generated_artifact(rel):
                    continue
                files += 1
                if files > _FS_MAX_FILES or time.monotonic() > deadline:
                    return _unknown_state()
                st = fp.lstat()
                h.update(f"{rel}:{st.st_mtime_ns}:{st.st_size}".encode("utf-8", "replace"))
                if st.st_size <= _FS_FILE_CONTENT_MAX and fp.is_file() and not fp.is_symlink():
                    content_bytes += st.st_size
                    if content_bytes > _FS_MAX_CONTENT_BYTES:
                        return _unknown_state()
                    h.update(hashlib.sha256(fp.read_bytes()).digest())
        return "fs-" + h.hexdigest()[:16]
    except Exception:
        return _unknown_state()


def compute_git_state_hash(cwd: str) -> str:
    """
    Compute a fast fingerprint of the current git working tree.
    Resolves git root directly so subdirectories and untracked nested files hash accurately.
    """
    if not cwd:
        return _unknown_state()
    cwd_path = Path(cwd)
    try:
        if not cwd_path.exists():
            return _unknown_state()
        git_root = _find_git_root(cwd_path)
    except OSError:  # a directory on the way cannot be searched: the state is unknown, not a crash
        return _unknown_state()
    if git_root is None:
        return _fs_fingerprint(cwd_path)

    try:
        head_sig = _read_git_head_fast(git_root)
        if not head_sig:
            head_proc = subprocess.run(
                ["git", "-C", str(git_root), "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if head_proc.returncode != 0:
                return _unknown_state()
            head_sig = head_proc.stdout.strip()

        status_proc = subprocess.run(
            ["git", "-C", str(git_root), "status", "--porcelain", "-uall"],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if status_proc.returncode != 0:
            return _unknown_state()
        h = hashlib.sha256()
        h.update(head_sig.encode("utf-8"))
        for line in status_proc.stdout.splitlines():
            if len(line) > 3:
                rel_path = line[3:].strip().strip('"').split(" -> ")[-1]
                if _is_generated_artifact(rel_path):
                    continue
            h.update(line.encode("utf-8"))
            if len(line) > 3:
                fp = git_root / rel_path
                if fp.is_file():
                    st = fp.stat()
                    h.update(f":{st.st_mtime_ns}:{st.st_size}".encode("utf-8"))
                    if st.st_size <= _CONTENT_HASH_MAX:
                        # Same size and same mtime can still hide an edit (coarse timestamps, restored mtimes).
                        try:
                            h.update(hashlib.sha256(fp.read_bytes()).digest())
                        except OSError:
                            pass
        return h.hexdigest()[:16]
    except Exception:
        # git timed out, is missing, or failed: the state is unknown, which must never be reported as "unchanged".
        return _unknown_state()


def _add_column(conn: sqlite3.Connection, sql: str) -> None:
    """Run an ALTER TABLE ADD COLUMN. Two processes opening a fresh or old state.db at the same moment can both see the
    column missing; the loser gets "duplicate column name", which means the column now exists, so it is not an error."""
    try:
        conn.execute(sql)
    except sqlite3.OperationalError as exc:
        if "duplicate column name" not in str(exc).lower():
            raise


# A hook call must never wait long on a contended database: the record is worth less than the wait.
# Windows holds a write lock longer than POSIX for the same work, and ten concurrent hook writers is
# an ordinary case in a busy session: 250 ms produced "database is locked" there and nowhere else.
# Short, because the store is created per hook call and a held lock must not become a stalled hook: macOS spends the
# whole busy timeout before it reports the lock (7.5s measured for one hook call there, against 0.2s on Linux for the
# same call). Contention is answered by the retry budget below rather than by one long wait.
STATE_BUSY_TIMEOUT_MS = 250
# Three bounded attempts: a lock may cost a few hundred milliseconds, never a stalled hook. Windows reports a held
# file as WinError 32 (PermissionError) rather than as a busy database; that arrives at open, where a retry costs
# nothing, so it does not need a larger attempt count - and a larger one stalled the hook for 5.6s in the test that
# holds the database open on purpose.
# Enough attempts that contention gets many chances inside the lock-wait budget; the budget, not this number, is what
# bounds a held lock. Ten threads on a slow Windows runner exhausted eight.
STATE_RETRY_ATTEMPTS = 40
# The budget for one store, which lives for one hook call: contention retries inside it until the budget is spent,
# and a lock that is really held exhausts it once and the hook carries on without the record. Ten threads contending
# for a moment still get their writes; a database held exclusive for twenty seconds costs this much and no more.
STATE_RETRY_DEADLINE_S = 2.5


def _is_lock_error(exc: BaseException) -> bool:
    """A held database, however the platform spells it.

    SQLite says "database is locked" on every platform, but Windows also reports the file as in use by another
    process - `PermissionError: [WinError 32]` - when a second connection opens while the first is still closing.
    That is the same contention and gets the same bounded retry; without it the record is lost and, in a test, the
    call raises.
    """
    if isinstance(exc, sqlite3.OperationalError):
        message = str(exc).lower()
        return "locked" in message or "busy" in message
    if isinstance(exc, PermissionError):
        message = str(exc).lower()
        return ("winerror 32" in message or "being used by another process" in message
                or "cannot access the file" in message)
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) == 32:
        return True
    return False


def _iso_time(ts: Any) -> str:
    """A metric's stored epoch seconds, as the local wall-clock string the rest of the reports use."""
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return ""


class StateStore:
    """Lightweight WAL-mode SQLite persistence with lock-retry backoff for concurrent agents."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._repairing = False
        _existed = self.db_path.parent.exists()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "posix" and not _existed:  # never chmod a pre-existing dir
                os.chmod(self.db_path.parent, 0o700)
        except OSError:
            pass
        self._secure_db_files()
        self._init_schema()
        self._secure_db_files()

    def _secure_db_files(self) -> None:
        """Make state.db (and its -wal/-shm siblings) owner-only, without touching a pre-existing parent dir.

        Owner-only is not a mode bit on Windows: `chmod` there toggles read-only and the permissions stay
        whatever the directory grants, so the call below goes through owneronly, which sets a protected
        DACL on Windows and the mode bits on POSIX, and reads the result back.

        The sidecars are sqlite's: they appear when the database is put in WAL mode, which `_init_schema`
        does, and this runs again after it, so they are hardened on the first use of the file rather than
        left inheriting the directory's ACL for the life of the store.
        """
        try:
            if not self.db_path.exists():
                os.close(os.open(str(self.db_path), os.O_CREAT | os.O_RDWR, 0o600))
        except OSError:
            pass
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(self.db_path) + suffix)
            if candidate.exists():
                restrict_to_owner(candidate)

    def _run_with_retry(self, fn: Callable[[], T]) -> T:
        """Bounded: a lock may cost a few hundred milliseconds, never a stalled hook.

        The hook runs on every tool call, so waiting on a lock is the wrong answer to contention -
        dropping the record and carrying on is the right one. Callers that care about the record
        (the CLI) catch the error, note it, and let the command proceed.

        A missing table is a different fault: the state directory was deleted while the process held
        it open, which is what `hookbrake wrap -- sh -c 'rm -rf "$HOOKBRAKE_HOME"'` does on purpose.
        That rebuilds the schema and carries on, because a state store that vanished is a lost record
        and never a failed command.
        """
        last_err: Exception | None = None
        for attempt in range(STATE_RETRY_ATTEMPTS):
            started = time.monotonic()
            try:
                result = fn()
                # A store that answers is never starved: the budget is for continuous failure, so it resets on
                # success. Sustained contention that keeps getting through therefore never trips it, and a database
                # that is really held - where nothing ever succeeds - still stops after the budget.
                self._lock_wait = 0.0
                return result
            except (sqlite3.OperationalError, PermissionError, OSError) as exc:
                if not _is_lock_error(exc) and isinstance(exc, sqlite3.OperationalError):
                    message = str(exc).lower()
                else:
                    message = str(exc).lower()
                if isinstance(exc, sqlite3.OperationalError) and "no such table" in message and not self._repairing:
                    self._repairing = True
                    try:
                        self._init_schema()
                    except Exception:  # noqa: BLE001 - a store that cannot be rebuilt stays a lost record
                        pass
                    finally:
                        self._repairing = False
                    continue
                if not _is_lock_error(exc):
                    raise
                last_err = exc
                # Only the time spent waiting on a lock counts against the budget: a store that answers is never
                # starved by a long-lived caller, and one that cannot answer gives up after STATE_RETRY_DEADLINE_S.
                self._lock_wait = getattr(self, "_lock_wait", 0.0) + (time.monotonic() - started)
                if self._lock_wait > STATE_RETRY_DEADLINE_S:
                    raise
                time.sleep(min(0.02 * (2 ** attempt) + random.uniform(0.0, 0.01), 0.1))
        assert last_err is not None
        raise last_err

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=STATE_BUSY_TIMEOUT_MS / 1000.0)
        try:
            conn.execute(f"PRAGMA busy_timeout={STATE_BUSY_TIMEOUT_MS}")
            with conn:
                yield conn
        finally:
            try:
                conn.close()
            except OSError:
                # Windows can refuse the close while another connection is still releasing the file. The write was
                # already committed by `with conn:`, so a close that loses the handle is not a failed command.
                pass

    def _init_schema(self) -> None:
        # Check and snapshot legacy state before initialization can modify its tables.
        from .migration import migrate

        self._run_with_retry(lambda: migrate(self.db_path))

        def _op() -> None:
            with self._connect() as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tool_calls (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id TEXT NOT NULL,
                        ts REAL NOT NULL,
                        tool_name TEXT NOT NULL,
                        args_hash TEXT NOT NULL,
                        git_hash TEXT NOT NULL,
                        output_hash TEXT NOT NULL DEFAULT '',
                        is_error INTEGER NOT NULL DEFAULT 0,
                        target_key TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                cols = {r[1] for r in conn.execute("PRAGMA table_info(tool_calls)").fetchall()}
                if "post_git_hash" not in cols:
                    _add_column(conn, "ALTER TABLE tool_calls ADD COLUMN post_git_hash TEXT NOT NULL DEFAULT ''")
                if "outcome" not in cols:
                    _add_column(conn, "ALTER TABLE tool_calls ADD COLUMN outcome TEXT NOT NULL DEFAULT 'unknown'")
                if "output_chars" not in cols:
                    _add_column(conn, "ALTER TABLE tool_calls ADD COLUMN output_chars INTEGER NOT NULL DEFAULT 0")
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_calls_session
                    ON tool_calls (session_id, id DESC)
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS staged_files (
                        session_id TEXT NOT NULL,
                        path TEXT NOT NULL,
                        kind TEXT NOT NULL DEFAULT 'staged',
                        ts REAL NOT NULL,
                        PRIMARY KEY (session_id, path, kind)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS metrics (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        session_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        chars_saved INTEGER NOT NULL DEFAULT 0,
                        secrets_redacted INTEGER NOT NULL DEFAULT 0,
                        reason TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                # One optimization decision is five distinct numbers, not one (audit finding B1): characters the
                # compaction removed, characters the optional additions put back, the signed net, the conservative
                # token saving, and the provider's own usage when a surface reports it (NULL when unknown).
                for _sql in (
                    "ALTER TABLE metrics ADD COLUMN gross_chars INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE metrics ADD COLUMN overhead_chars INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE metrics ADD COLUMN est_tokens_saved INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE metrics ADD COLUMN provider_usage_tokens INTEGER",
                    "ALTER TABLE metrics ADD COLUMN decision TEXT NOT NULL DEFAULT ''",
                ):
                    _add_column(conn, _sql)

        self._run_with_retry(_op)

    def record_call(
        self,
        session_id: str,
        tool_name: str,
        args_hash: str,
        git_hash: str,
        target_key: str = "",
        output_hash: str = "",
        is_error: bool = False,
    ) -> int:
        """Record a call and return its row id, which a caller can pass back to attach_post_result."""
        def _op() -> int:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO tool_calls (session_id, ts, tool_name, args_hash, git_hash, output_hash, is_error, target_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (session_id, time.time(), tool_name, args_hash, git_hash, output_hash, int(is_error), target_key),
                )
                return int(cur.lastrowid)

        return self._run_with_retry(_op)

    def attach_post_result(
        self,
        session_id: str,
        tool_name: str,
        output_hash: str,
        is_error: bool,
        git_hash: str | None = None,
        outcome: str | None = None,
        call_id: int | None = None,
        args_hash: str | None = None,
        output_chars: int = 0,
    ) -> None:
        """Attach execution outcome hash to the most recent matching call in the session.

        git_hash, when given, is the worktree fingerprint taken AFTER the call (stored as post_git_hash). The retry check
        compares the next call's pre-call fingerprint with it, so the state this call left behind is the baseline: a
        command that rewrites its own outputs does not look like progress, while an edit made between calls still does.

        outcome is "success" or "failure" only when the caller observed the exit status itself (the wrapper does).
        Hook payloads that do not carry a verified exit status leave it unset, which is stored as "unknown" and keeps
        the normal retry limit. An unset outcome never overwrites a recorded one.

        Attribution: call_id (from record_call) targets that exact row (an unknown id attaches nothing), so interleaved or concurrent identical calls
        cannot receive each other's result. Without it the newest row of the session and tool is used, preferring one
        with the same args_hash when given (and, when storing the post-run fingerprint, one still waiting for it).
        """
        def _op() -> None:
            with self._connect() as conn:
                row = None
                if call_id is not None:
                    row = conn.execute(
                        "SELECT id FROM tool_calls WHERE id = ? AND session_id = ?", (call_id, session_id)
                    ).fetchone()
                if row is None and call_id is None and args_hash:
                    # Only the call that stores the post-run fingerprint prefers a row still waiting for one; a later
                    # call for the same tool result (no fingerprint) then lands on the same, newest row.
                    order = "(post_git_hash = '') DESC, id DESC" if git_hash else "id DESC"
                    row = conn.execute(
                        f"""
                        SELECT id FROM tool_calls
                        WHERE session_id = ? AND tool_name = ? AND args_hash = ?
                        ORDER BY {order} LIMIT 1
                        """,
                        (session_id, tool_name, args_hash),
                    ).fetchone()
                if row is None and call_id is None:
                    row = conn.execute(
                        """
                        SELECT id FROM tool_calls
                        WHERE session_id = ? AND tool_name = ?
                        ORDER BY id DESC LIMIT 1
                        """,
                        (session_id, tool_name),
                    ).fetchone()
                if row:
                    conn.execute(
                        "UPDATE tool_calls SET output_hash = ?, is_error = ?, output_chars = ? WHERE id = ?",
                        (output_hash, int(is_error), max(0, int(output_chars)), row[0]),
                    )
                    if git_hash:
                        conn.execute("UPDATE tool_calls SET post_git_hash = ? WHERE id = ?", (git_hash, row[0]))
                    if outcome in ("success", "failure"):
                        conn.execute("UPDATE tool_calls SET outcome = ? WHERE id = ?", (outcome, row[0]))

        self._run_with_retry(_op)

    def recent_calls(self, session_id: str, limit: int = 12) -> List[CallRecord]:
        def _op() -> List[CallRecord]:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT session_id, ts, tool_name, args_hash, git_hash, output_hash, is_error, target_key, post_git_hash, outcome
                    FROM tool_calls
                    WHERE session_id = ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (session_id, limit),
                ).fetchall()
            return [
                CallRecord(
                    session_id=r[0],
                    ts=r[1],
                    tool_name=r[2],
                    args_hash=r[3],
                    git_hash=r[4],
                    output_hash=r[5],
                    is_error=bool(r[6]),
                    target_key=r[7],
                    post_git_hash=r[8],
                    outcome=r[9],
                )
                for r in reversed(rows)
            ]

        return self._run_with_retry(_op)

    def record_metric(
        self,
        session_id: str,
        event_type: str,
        chars_saved: int = 0,
        secrets_redacted: int = 0,
        reason: str = "",
        gross_chars: int = 0,
        overhead_chars: int = 0,
        est_tokens_saved: int = 0,
        provider_usage_tokens: int | None = None,
        decision: str = "",
    ) -> None:
        """Record one event. `chars_saved` is the signed net character saving (negative means the payload grew)."""

        def _op() -> None:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO metrics (ts, session_id, event_type, chars_saved, secrets_redacted, reason,
                                         gross_chars, overhead_chars, est_tokens_saved, provider_usage_tokens, decision)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (time.time(), session_id, event_type, chars_saved, secrets_redacted, reason,
                     gross_chars, overhead_chars, est_tokens_saved, provider_usage_tokens, decision),
                )

        self._run_with_retry(_op)

    def record_staged_files(self, session_id: str, paths, kind: str = "staged") -> None:
        """Remember a path this session touched, and in what way.

        `kind` is the provenance: "staged" for a file written from a decoded payload (row 61), "secret-read"
        for a credential file the session has read (the read half of the egress family). One table, one
        propagation rule, one place the checks look.
        """
        if not session_id or not paths:
            return

        def _op() -> None:
            with self._connect() as conn:
                conn.executemany(
                    "INSERT OR IGNORE INTO staged_files (session_id, path, kind, ts) VALUES (?,?,?,?)",
                    [(session_id, p, kind, time.time()) for p in paths])

        self._run_with_retry(_op)

    def staged_files(self, session_id: str, kind: str = "staged") -> List[str]:
        if not session_id:
            return []

        def _op() -> List[str]:
            with self._connect() as conn:
                rows = conn.execute("SELECT path FROM staged_files WHERE session_id = ? AND kind = ?",
                                    (session_id, kind)).fetchall()
                return [r[0] for r in rows]

        try:
            return self._run_with_retry(_op)
        except Exception:  # noqa: BLE001 - no record means no taint, never a failed command
            return []

    def rewrite_evidence(self) -> Dict[str, Any]:
        """Whether a rewrite was issued and whether the wrapped command it issued actually ran.

        The two halves come from different processes: the hook records `rewrite_issued` when it hands the host a
        wrapped command, and the wrapper records `wrap_ran` when it starts. The session id is the only thing that ties
        them together, so this is a join and never an inference: one row without the other is its own state.
        """

        def _op() -> Dict[str, Any]:
            with self._connect() as conn:
                issued = conn.execute(
                    "SELECT ts, session_id FROM metrics WHERE event_type = 'rewrite_issued' "
                    "ORDER BY ts DESC LIMIT 1").fetchone()
                ran = conn.execute(
                    "SELECT ts, session_id FROM metrics WHERE event_type = 'wrap_ran' "
                    "ORDER BY ts DESC LIMIT 1").fetchone()
                applied = None
                if issued:
                    applied = conn.execute(
                        "SELECT ts FROM metrics WHERE event_type = 'wrap_ran' AND session_id = ? "
                        "ORDER BY ts DESC LIMIT 1", (issued[1],)).fetchone()
            return {"issued": issued, "ran": ran, "applied": applied}

        try:
            found = self._run_with_retry(_op)
        except Exception:  # noqa: BLE001 - a report must never fail because the store is busy
            return {"state": "unknown", "evidence": "could not read the state store"}
        issued, ran, applied = found.get("issued"), found.get("ran"), found.get("applied")
        if issued and applied:
            return {"state": "applied", "at": _iso_time(applied[0]), "session": issued[1],
                    "evidence": f"the rewrite issued for session {issued[1]} ran at {_iso_time(applied[0])}"}
        if issued:
            return {"state": "issued-never-ran", "at": _iso_time(issued[0]), "session": issued[1],
                    "evidence": f"a rewrite was issued for session {issued[1]} at {_iso_time(issued[0])} "
                                f"and no wrapped command has run for it"}
        if ran:
            return {"state": "ran-no-rewrite", "at": _iso_time(ran[0]), "session": ran[1],
                    "evidence": f"a wrapped command ran for session {ran[1]} at {_iso_time(ran[0])} "
                                f"with no rewrite issued for it"}
        return {"state": "none", "evidence": "no rewrite has been issued"}

    def has_metric(self, session_id: str, event_type: str) -> bool:
        def _op() -> bool:
            with self._connect() as conn:
                return conn.execute(
                    "SELECT 1 FROM metrics WHERE session_id = ? AND event_type = ? LIMIT 1", (session_id, event_type)
                ).fetchone() is not None

        return self._run_with_retry(_op)

    def session_usage(self, session_id: str, args_hash: str | None = None):
        """Return (calls so far, timestamp of the first call or 0.0, calls with this args_hash or None)."""
        def _op():
            with self._connect() as conn:
                n, first = conn.execute(
                    "SELECT COUNT(*), COALESCE(MIN(ts), 0) FROM tool_calls WHERE session_id = ?", (session_id,)
                ).fetchone()
                same = None
                if args_hash is not None:
                    same = conn.execute(
                        "SELECT COUNT(*) FROM tool_calls WHERE session_id = ? AND args_hash = ?", (session_id, args_hash)
                    ).fetchone()[0]
            return int(n), float(first), (int(same) if same is not None else None)

        return self._run_with_retry(_op)

    def metrics_by_day(self, since_ts: float) -> List[Dict[str, Any]]:
        """Per-day counters for the savings ledger: trimmed chars, compactions, blocks, secrets. Local dates."""

        def _op() -> List[Dict[str, Any]]:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') AS day,
                           COUNT(*),
                           -- loop_blocked carries the size of the output a blocked repeat would have produced: it
                           -- is an avoided cost, not a saving this run delivered, and get_lifetime_stats already
                           -- keeps it out of chars_saved. One definition, so `stats` and `ledger` cannot disagree.
                           COALESCE(SUM(CASE WHEN event_type != 'loop_blocked' THEN chars_saved ELSE 0 END), 0),
                           COALESCE(SUM(CASE WHEN event_type = 'post_processed' THEN 1 ELSE 0 END), 0),
                           COALESCE(SUM(CASE WHEN event_type = 'loop_blocked' THEN 1 ELSE 0 END), 0),
                           COALESCE(SUM(CASE WHEN event_type = 'cap_blocked' THEN 1 ELSE 0 END), 0),
                           COALESCE(SUM(CASE WHEN event_type = 'budget_blocked' THEN 1 ELSE 0 END), 0),
                           COALESCE(SUM(CASE WHEN event_type = 'firewall_blocked' THEN 1 ELSE 0 END), 0),
                           COALESCE(SUM(secrets_redacted), 0)
                    FROM metrics WHERE ts >= ? AND event_type != 'probe_blocked' GROUP BY day ORDER BY day
                    """,
                    (float(since_ts),),
                ).fetchall()
            return [
                {
                    "day": r[0],
                    "events": int(r[1]),
                    "trimmed_chars": int(r[2]),
                    "compactions": int(r[3]),
                    "loops_blocked": int(r[4]),
                    "cap_blocks": int(r[5]),
                    "budget_blocks": int(r[6]),
                    "firewall_blocks": int(r[7]),
                    "secrets_redacted": int(r[8]),
                }
                for r in rows
            ]

        return self._run_with_retry(_op)

    def metrics_by_session(self, since_ts: float, limit: int = 20) -> List[Dict[str, Any]]:
        """Top sessions in the window by characters trimmed (for the savings ledger)."""

        def _op() -> List[Dict[str, Any]]:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT session_id,
                           COALESCE(SUM(chars_saved), 0),
                           COALESCE(SUM(CASE WHEN event_type = 'post_processed' THEN 1 ELSE 0 END), 0),
                           COALESCE(SUM(secrets_redacted), 0)
                    FROM metrics WHERE ts >= ? GROUP BY session_id
                    ORDER BY 2 DESC, session_id LIMIT ?
                    """,
                    (float(since_ts), int(limit)),
                ).fetchall()
            return [
                {
                    "session_id": r[0],
                    "trimmed_chars": int(r[1]),
                    "compactions": int(r[2]),
                    "secrets_redacted": int(r[3]),
                }
                for r in rows
            ]

        return self._run_with_retry(_op)

    def last_output_chars(self, session_id: str, target_key: str) -> int:
        """Size of the most recent recorded output for this target in this session, or 0 when unknown.

        Used to estimate what a blocked repeat would have cost: a repeated command tends to produce a
        same-sized output. 0 means unknown (no recorded output yet), never a claim the output is empty.
        """
        def _op() -> int:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT output_chars FROM tool_calls
                    WHERE session_id = ? AND target_key = ? AND output_chars > 0
                    ORDER BY id DESC LIMIT 1
                    """,
                    (session_id, target_key),
                ).fetchone()
            return int(row[0]) if row else 0

        return self._run_with_retry(_op)

    def get_lifetime_stats(self) -> Dict[str, int]:
        def _op() -> Dict[str, int]:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT
                        COUNT(*),
                        COALESCE(SUM(CASE WHEN event_type != 'loop_blocked' THEN chars_saved ELSE 0 END), 0),
                        COALESCE(SUM(secrets_redacted), 0),
                        COALESCE(SUM(CASE WHEN event_type = 'loop_blocked' THEN 1 ELSE 0 END), 0),
                        COALESCE(SUM(CASE WHEN event_type = 'firewall_blocked' THEN 1 ELSE 0 END), 0),
                        COALESCE(SUM(CASE WHEN event_type = 'loop_blocked' THEN chars_saved ELSE 0 END), 0)
                    FROM metrics WHERE event_type != 'probe_blocked'
                    """
                ).fetchone()
                total_calls = conn.execute("SELECT COUNT(*) FROM tool_calls").fetchone()[0]
            chars_saved = int(row[1])
            loop_avoided_chars = int(row[5])
            return {
                "total_calls_observed": int(total_calls),
                "total_events_triggered": int(row[0]),
                "chars_saved": chars_saved,
                "estimated_tokens_saved": chars_saved // 4,
                "secrets_redacted": int(row[2]),
                "loops_blocked": int(row[3]),
                "firewall_blocks": int(row[4]),
                "loop_avoided_output_chars_est": loop_avoided_chars,
                "loop_avoided_output_tokens_est": loop_avoided_chars // 4,
            }

        return self._run_with_retry(_op)


class TolerantStore:
    """A store that cannot fail the caller.

    The hook runs on every tool call, so a locked, corrupt or unwritable database must not decide
    anything. Every method is proxied; on a database or filesystem error the call returns the
    harmless default for that method (no history, no count, no record) and one line is written to
    stderr. A read that fails returns "no history", which can only make a soft feature quieter -
    never a denial.
    """

    # method -> the value that means "nothing known"
    DEFAULTS: Dict[str, Any] = {
        "recent_calls": list,
        "session_usage": dict,
        "metrics_by_day": list,
        "metrics_by_session": list,
        "get_lifetime_stats": dict,
        "last_output_chars": int,
        "has_metric": bool,
        "record_call": int,
        "attach_post_result": None,
        "record_metric": None,
        "close": None,
    }

    def __init__(self, store: Any, note: Optional[Callable[[str], None]] = None):
        self._store = store
        self._note = note or (lambda message: sys.stderr.write(f"[hookbrake] {message}\n"))
        self.errors = 0

    def __getattr__(self, name: str):
        target = getattr(self._store, name)
        if not callable(target):
            return target
        default_factory = self.DEFAULTS.get(name, lambda: None)

        def call(*args, **kwargs):
            try:
                return target(*args, **kwargs)
            except (sqlite3.Error, OSError) as exc:
                self.errors += 1
                if self.errors == 1:      # one line per process, not one per call
                    try:
                        self._note(f"state store unavailable ({exc.__class__.__name__}: {exc}); "
                                   f"continuing without it")
                    except Exception:
                        pass
                return default_factory() if callable(default_factory) else default_factory

        return call
