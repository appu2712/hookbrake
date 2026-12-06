"""Tamper-evident action log: a hash-chained JSONL file of what the agent tried and what HookBrake decided.

Each line holds the SHA-256 of the previous line, so editing or deleting a line in the middle breaks the
chain and `hookbrake log verify` reports where. This is tamper-EVIDENT, not tamper-proof: someone who can
write the file can rewrite the whole chain, and cutting lines off the END is only caught if you keep the
head hash printed by `verify` somewhere else (`--expect-head`). Commands are secret-redacted and cut to
300 characters before they are stored. Off by default (it keeps a record of commands on disk).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

GENESIS = "0" * 64
MAX_SUMMARY = 300
LOCK_WAIT_S = 1.0


def log_path(home: Path) -> Path:
    return home / "actions.log"


def _digest(prev: str, body: Dict[str, Any]) -> str:
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((prev + canon).encode("utf-8")).hexdigest()


def _last_record(path: Path) -> Tuple[int, str]:
    """(seq, hash) of the last line, or (0, GENESIS) for an empty log."""
    if not path.exists() or path.stat().st_size == 0:
        return 0, GENESIS
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - 8192))
        lines = fh.read().decode("utf-8", errors="replace").splitlines()
    for line in reversed(lines):
        try:
            rec = json.loads(line)
            return int(rec["seq"]), str(rec["hash"])
        except Exception:
            continue
    return 0, GENESIS


class _Lock:
    def __init__(self, path: Path):
        self.path = path.with_suffix(".lock")
        self.fd: Optional[int] = None

    def __enter__(self) -> bool:
        deadline = time.time() + LOCK_WAIT_S
        while time.time() < deadline:
            try:
                self.fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                return True
            except FileExistsError:
                try:  # a lock left by a crashed process
                    if time.time() - self.path.stat().st_mtime > 10:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
                time.sleep(0.01)
        return False

    def __exit__(self, *exc: Any) -> None:
        if self.fd is not None:
            os.close(self.fd)
            try:
                self.path.unlink()
            except OSError:
                pass


def append(home: Path, session: str, tool: str, summary: str, decision: str, rule: str = "") -> bool:
    """Add one record. Returns False if it could not (lock timeout); the caller ignores that."""
    from .redactor import redact_secrets

    path = log_path(home)
    home.mkdir(parents=True, exist_ok=True)
    text = redact_secrets(summary or "").text.replace("\n", " ")[:MAX_SUMMARY]
    with _Lock(path) as got:
        if not got:
            return False
        seq, prev = _last_record(path)
        body = {"seq": seq + 1, "ts": round(time.time(), 3), "session": session, "tool": tool,
                "summary": text, "decision": decision, "rule": rule, "prev": prev}
        rec = dict(body, hash=_digest(prev, body))
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    return True


def _records(path: Path) -> Iterator[Tuple[int, Optional[Dict[str, Any]], str]]:
    with open(path, "rb") as fh:
        for n, raw in enumerate(fh, 1):
            line = raw.decode("utf-8", errors="replace").rstrip("\n")
            try:
                rec = json.loads(line)
                yield n, (rec if isinstance(rec, dict) else None), line
            except ValueError:
                yield n, None, line


def verify(home: Path, expect_head: str = "") -> Dict[str, Any]:
    path = log_path(home)
    if not path.exists():
        return {"ok": True, "records": 0, "head": GENESIS, "problem": "", "note": "no log yet"}
    prev, seq, count = GENESIS, 0, 0
    for n, rec, _ in _records(path):
        if rec is None:
            return {"ok": False, "records": count, "head": prev, "problem": f"line {n} is not valid JSON"}
        body = {k: v for k, v in rec.items() if k != "hash"}
        if rec.get("prev") != prev:
            return {"ok": False, "records": count, "head": prev, "problem": f"line {n}: chain broken (a line before it was changed, removed or reordered)"}
        if _digest(prev, body) != rec.get("hash"):
            return {"ok": False, "records": count, "head": prev, "problem": f"line {n}: contents do not match their hash (edited)"}
        if rec.get("seq") != seq + 1:
            return {"ok": False, "records": count, "head": prev, "problem": f"line {n}: sequence number jumps (lines missing)"}
        prev, seq, count = rec["hash"], rec["seq"], count + 1
    if expect_head and expect_head != prev:
        return {"ok": False, "records": count, "head": prev, "problem": "head hash differs from the one you saved (lines were cut off the end or added)"}
    return {"ok": True, "records": count, "head": prev, "problem": ""}


def export_rows(home: Path) -> List[Dict[str, Any]]:
    path = log_path(home)
    if not path.exists():
        return []
    return [rec for _, rec, _ in _records(path) if rec]


def to_csv(rows: List[Dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["seq", "ts", "session", "tool", "decision", "rule", "summary", "hash"])
    for r in rows:
        w.writerow([r.get(k, "") for k in ("seq", "ts", "session", "tool", "decision", "rule", "summary", "hash")])
    return buf.getvalue()
