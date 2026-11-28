"""SQLite session state store and fast git working-tree digest."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List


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


def _find_git_root(start: Path) -> Path | None:
    cur = start.resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def compute_git_state_hash(cwd: str) -> str:
    """
    Compute a fast (<15ms) fingerprint of the current git working tree.
    Skips spawning git outside repositories and captures HEAD + dirty file mtimes/sizes.
    """
    if not cwd:
        return "nocwd"
    cwd_path = Path(cwd)
    if not cwd_path.exists():
        return "nocwd"
    if _find_git_root(cwd_path) is None:
        return "nogit"

    try:
        head_proc = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if head_proc.returncode != 0:
            return "nogit"

        status_proc = subprocess.run(
            ["git", "-C", cwd, "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        h = hashlib.sha256()
        h.update(head_proc.stdout.strip().encode("utf-8"))
        for line in status_proc.stdout.splitlines():
            h.update(line.encode("utf-8"))
            if len(line) > 3:
                rel_path = line[3:].strip().strip('"').split(" -> ")[-1]
                fp = cwd_path / rel_path
                if fp.is_file():
                    st = fp.stat()
                    h.update(f":{st.st_mtime_ns}:{st.st_size}".encode("utf-8"))
        return h.hexdigest()[:16]
    except Exception:
        return "nogit"


class StateStore:
    """Lightweight SQLite persistence for rolling tool call history and telemetry."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=1.0)
        try:
            conn.execute("PRAGMA busy_timeout=1000")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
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
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_calls_session
                ON tool_calls (session_id, id DESC)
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

    def record_call(
        self,
        session_id: str,
        tool_name: str,
        args_hash: str,
        git_hash: str,
        target_key: str = "",
        output_hash: str = "",
        is_error: bool = False,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_calls (session_id, ts, tool_name, args_hash, git_hash, output_hash, is_error, target_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, time.time(), tool_name, args_hash, git_hash, output_hash, int(is_error), target_key),
            )

    def attach_post_result(self, session_id: str, tool_name: str, output_hash: str, is_error: bool) -> None:
        """Attach execution outcome hash to the most recent matching call in the session."""
        with self._connect() as conn:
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
                    "UPDATE tool_calls SET output_hash = ?, is_error = ? WHERE id = ?",
                    (output_hash, int(is_error), row[0]),
                )

    def recent_calls(self, session_id: str, limit: int = 12) -> List[CallRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, ts, tool_name, args_hash, git_hash, output_hash, is_error, target_key
                FROM tool_calls
                WHERE session_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        # Return chronological order (oldest first)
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
            )
            for r in reversed(rows)
        ]

    def record_metric(
        self,
        session_id: str,
        event_type: str,
        chars_saved: int = 0,
        secrets_redacted: int = 0,
        reason: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO metrics (ts, session_id, event_type, chars_saved, secrets_redacted, reason)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (time.time(), session_id, event_type, chars_saved, secrets_redacted, reason),
            )

    def get_lifetime_stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*),
                    COALESCE(SUM(chars_saved), 0),
                    COALESCE(SUM(secrets_redacted), 0),
                    COALESCE(SUM(CASE WHEN event_type = 'loop_blocked' THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN event_type = 'firewall_blocked' THEN 1 ELSE 0 END), 0)
                FROM metrics
                """
            ).fetchone()
            total_calls = conn.execute("SELECT COUNT(*) FROM tool_calls").fetchone()[0]
        chars_saved = int(row[1])
        return {
            "total_calls_observed": int(total_calls),
            "total_events_triggered": int(row[0]),
            "chars_saved": chars_saved,
            "estimated_tokens_saved": chars_saved // 4,
            "secrets_redacted": int(row[2]),
            "loops_blocked": int(row[3]),
            "firewall_blocks": int(row[4]),
        }
