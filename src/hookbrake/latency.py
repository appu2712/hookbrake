"""Hook latency log and report.

Each `hookbrake hook` call appends one short line (phase, milliseconds) to latency.log in the HookBrake
home. `hookbrake latency` summarises it. The time is measured inside the process, from the start of the
handler: it does not include Python start-up or import time, which the report says plainly.
Switch off with HOOKBRAKE_DISABLE=latency. Any error is ignored.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Dict, List

MAX_BYTES = 512 * 1024
KEEP_LINES = 2000


def _lock(fd: int) -> None:
    """Exclusive advisory lock where the platform has one; a no-op elsewhere (the append stays atomic)."""
    try:
        import fcntl
    except ImportError:
        _lock_windows(fd)
        return
    if not hasattr(fcntl, "flock"):
        # An fcntl without flock is not a POSIX shape either; falling back beats raising AttributeError on the way to
        # writing a metrics line, which is what a platform without advisory locks would have done.
        _lock_windows(fd)
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError:
        pass


def _lock_windows(fd: int) -> None:
    """Windows has no fcntl. `msvcrt.locking` on the first byte gives the same exclusivity for our appends.

    Two limits are stated rather than implied: the lock is mandatory only for processes that also take it (a writer
    that ignores it can still append), and locking byte 0 of a file opened for append relies on the byte existing,
    which is why the seek is best-effort and a failure leaves the atomic single-write append in place.
    """
    try:
        import msvcrt
    except ImportError:
        return
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
    except OSError:
        pass


def _unlock_windows(fd: int) -> None:
    try:
        import msvcrt
    except ImportError:
        return
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


def _unlock(fd: int) -> None:
    try:
        import fcntl
    except ImportError:
        _unlock_windows(fd)
        return
    if not hasattr(fcntl, "flock"):
        _unlock_windows(fd)
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def _trim(fd: int, path: Path) -> None:
    """Keep the newest KEEP_LINES lines, atomically, while the caller holds the exclusive lock."""
    import tempfile

    if os.fstat(fd).st_size <= MAX_BYTES:
        return
    with os.fdopen(os.dup(fd), "r", encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()[-KEEP_LINES:]
    data = ("\n".join(lines) + "\n").encode("utf-8")
    fd_tmp, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd_tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, path)
        return
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        # Windows refuses to replace a file that is open, so the atomic swap cannot happen there while the caller holds
        # the descriptor. Rewriting in place under the same lock keeps the trim working; without this the failure was
        # swallowed by the caller and the log grew without bound (12,290 bytes against a 4,000-byte cap on the Windows
        # runner). The in-place path is not atomic for a concurrent reader, which is why it is the fallback and not the
        # first choice, and it still happens under the exclusive lock.
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, data)
        os.ftruncate(fd, len(data))


def record(home: Path, phase: str, started: float, outcome: str = "") -> None:
    ms = (time.perf_counter() - started) * 1000.0
    path = home / "latency.log"
    home.mkdir(parents=True, exist_ok=True)
    # Audit finding C10: the trim used to be a read-modify-write outside any lock, so a line appended between the
    # read and the rewrite was lost. The trim now runs under the same exclusive lock as the append, writes to a
    # unique temp file and replaces atomically, and a trim failure costs nothing: the append still happens.
    fd = os.open(str(path), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        _lock(fd)
        try:
            try:
                _trim(fd, path)
            except OSError:
                pass
            if os.fstat(fd).st_ino != os.stat(path).st_ino:
                # The trim replaced the file; append to the new one so the line is not written to the old inode.
                os.close(fd)
                fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                _lock(fd)
            os.write(fd, f"{time.time():.0f} {phase} {ms:.1f} {outcome}\n".encode("utf-8"))
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def _pct(vals: List[float], p: float) -> float:
    s = sorted(vals)
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


def summarize(home: Path) -> Dict[str, dict]:
    path = home / "latency.log"
    by: Dict[str, List[float]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 3:
                try:
                    by.setdefault(parts[1], []).append(float(parts[2]))
                except ValueError:
                    continue
    return {
        ph: {"calls": len(v), "p50_ms": round(_pct(v, 0.5), 1), "p95_ms": round(_pct(v, 0.95), 1), "max_ms": round(max(v), 1),
             "total_ms": round(sum(v), 1)}
        for ph, v in by.items() if v
    }
