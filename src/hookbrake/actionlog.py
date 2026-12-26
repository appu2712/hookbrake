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
from .owneronly import restrict_to_owner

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


def append(home: Path, session: str, tool: str, summary: str, decision: str, rule: str = "", max_bytes: int = 0, keep_archives: int = 10) -> bool:
    """Add one record. Returns False if it could not (lock timeout); the caller ignores that."""
    from .redactor import redact_secrets

    path = log_path(home)
    home.mkdir(parents=True, exist_ok=True)
    if max_bytes:
        maybe_rotate(home, max_bytes, keep_archives)
    text = redact_secrets(summary or "", strict=True).text.replace("\n", " ")[:MAX_SUMMARY]
    with _Lock(path) as got:
        if not got:
            return False
        seq, prev = _last_record(path)
        body = {"seq": seq + 1, "ts": round(time.time(), 3), "pid": os.getpid(), "session": session, "tool": tool,
                "summary": text, "decision": decision, "rule": rule, "prev": prev}
        rec = dict(body, hash=_digest(prev, body))
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        # The chain is the record of what was allowed and denied: owner-only on Windows too, where the 0600
        # above is a mode number the platform ignores.
        restrict_to_owner(path)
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


DEFAULT_KEEP_ARCHIVES = 10


def archives(home: Path) -> List[Path]:
    """Rotated archive files, oldest first."""
    return sorted(home.glob("actions-*.log"))


def rotate(home: Path, keep_archives: int = DEFAULT_KEEP_ARCHIVES) -> Dict[str, Any]:
    """Move the current log to an archive and start a fresh chain anchored to the archive's head hash.

    Rotation never rewrites a record: the archive keeps its own intact chain (verify it as its own
    home), and the new chain's first record carries the archive name + head hash, so continuity is
    provable for as long as the archive is kept. Oldest archives beyond keep_archives are pruned;
    pruning an archive cannot break the live chain (the anchor hash remains in it).
    """
    path = log_path(home)
    if not path.exists() or path.stat().st_size == 0:
        return {"rotated": False, "reason": "no log yet", "archived": "", "pruned": 0}
    with _Lock(path) as got:
        if not got:
            return {"rotated": False, "reason": "lock timeout", "archived": "", "pruned": 0}
        check = verify(home)
        if not check["ok"]:
            # A chain that does not verify is evidence, not a rotation candidate: rotating it would move the
            # tampered file into an archive and anchor a fresh, clean-looking chain to a hash that hides the
            # edit (audit finding C5).
            return {"rotated": False, "reason": f"chain does not verify ({check['problem']}); the log was left as it is",
                    "archived": "", "pruned": 0}
        head = check["head"]
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        archive = home / f"actions-{stamp}-{head[:12]}.log"  # head-derived: unique per chain state, collision-proof across same-second rotations
        os.replace(path, archive)
        restrict_to_owner(archive)
        body = {"seq": 1, "ts": round(time.time(), 3), "session": "hookbrake", "tool": "log",
                "summary": f"rotated to {archive.name}", "decision": "rotate",
                "rule": f"archive_head:{head}", "prev": GENESIS}
        rec = dict(body, hash=_digest(GENESIS, body))
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        # The chain is the record of what was allowed and denied: owner-only on Windows too, where the 0600
        # above is a mode number the platform ignores.
        restrict_to_owner(path)
        pruned = 0
        old = archives(home)
        for victim in old[: max(0, len(old) - max(1, keep_archives))]:
            try:
                victim.unlink()
                pruned += 1
            except OSError:
                pass
        return {"rotated": True, "reason": "", "archived": archive.name, "archive_head": head, "pruned": pruned}


def maybe_rotate(home: Path, max_bytes: int, keep_archives: int = DEFAULT_KEEP_ARCHIVES) -> Dict[str, Any]:
    """Rotate when the live log is at/over max_bytes. max_bytes 0 means never (default)."""
    if not max_bytes or max_bytes < 1:
        return {"rotated": False, "reason": "off", "archived": "", "pruned": 0}
    path = log_path(home)
    try:
        if not path.exists() or path.stat().st_size < max_bytes:
            return {"rotated": False, "reason": "under limit", "archived": "", "pruned": 0}
    except OSError:
        return {"rotated": False, "reason": "stat failed", "archived": "", "pruned": 0}
    return rotate(home, keep_archives)
