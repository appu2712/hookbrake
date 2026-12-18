"""Audit findings C9 and C10: a warning that fires on source text, and a trim that loses concurrent writes."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import latency, ratelimit  # noqa: E402


# ------------------------------------------------------------------ C9

def test_C9_ordinary_source_text_does_not_trip_the_warning():
    """`rows = 429` and `rate_limit_warning: bool = False` are code, not an API rejection."""
    assert ratelimit.scan_output("rows = 429\n") == ""
    assert ratelimit.scan_output("rate_limit_warning: bool = False\n") == ""
    assert ratelimit.scan_output("status = 4290\n") == ""


def test_C9_a_real_rejection_still_trips_it():
    assert ratelimit.scan_output("HTTP/1.1 429 Too Many Requests") == "HTTP 429"
    assert ratelimit.scan_output("status code: 429") == "HTTP 429"
    assert ratelimit.scan_output("429 Too Many Requests") == "429 Too Many Requests"
    assert ratelimit.scan_output("the API rate limit was hit") == "rate limit message"
    assert ratelimit.scan_output("You are being rate-limited") == "rate limit message"
    assert ratelimit.scan_output("quota exceeded for this project") == "quota exceeded"
    assert ratelimit.scan_output("retry-after: 30") == "retry-after header"


# ------------------------------------------------------------------ C10

def test_C10_a_write_arriving_during_a_trim_survives(tmp_path, monkeypatch):
    """The trim used to be a read-modify-write outside any lock: a line appended in between was lost.

    The window is made explicit here: the trim reads, pauses, then rewrites. A writer arriving inside that pause must
    still end up in the log. Before the fix it did not, and its fd also pointed at the file the rewrite replaced.
    """
    import os as _os
    import time as _time

    monkeypatch.setattr(latency, "MAX_BYTES", 200)
    monkeypatch.setattr(latency, "KEEP_LINES", 5)
    home = tmp_path / "hb"
    home.mkdir()
    log = home / "latency.log"
    log.write_bytes(("".join("%d old %d.0 \n" % (i, i) for i in range(60))).encode("utf-8"))

    def slow_trim(fd, path):
        if _os.fstat(fd).st_size <= latency.MAX_BYTES:
            return
        with _os.fdopen(_os.dup(fd), "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()[-latency.KEEP_LINES:]
        _time.sleep(0.25)  # the window the old code left open
        tmp = path.with_name(path.name + ".slow")
        tmp.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        _os.replace(tmp, path)

    monkeypatch.setattr(latency, "_trim", slow_trim)

    trimmer = threading.Thread(target=lambda: latency.record(home, "pre_tool", _time.perf_counter(), "trimmed"))
    trimmer.start()
    _time.sleep(0.05)
    latency.record(home, "post_tool", _time.perf_counter(), "concurrent")
    trimmer.join()

    text = log.read_text(encoding='utf-8')
    assert "concurrent" in text, "a write that arrived during the trim was lost"


def test_C10_the_log_stays_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(latency, "MAX_BYTES", 4_000)
    monkeypatch.setattr(latency, "KEEP_LINES", 40)
    home = tmp_path / "hb"
    home.mkdir()
    for i in range(400):
        latency.record(home, "post_tool", __import__("time").perf_counter(), "x%d" % i)
    size = (home / "latency.log").stat().st_size
    assert size <= 4_000 + 200, f"log grew to {size} bytes past its cap"


def test_the_trim_still_happens_when_the_atomic_replace_is_refused(tmp_path, monkeypatch):
    """Windows refuses to replace a file that is open, so the atomic swap cannot work there.

    Before this fallback the failure was swallowed by the caller and the log grew without bound: the Windows runner
    reported 12,290 bytes against a 4,000-byte cap. The trim must still happen, in place, under the same lock.
    """
    import os as _os

    monkeypatch.setattr(latency, "MAX_BYTES", 4_000)
    monkeypatch.setattr(latency, "KEEP_LINES", 40)
    home = tmp_path / "hb-fallback"
    home.mkdir()

    def refuse(*_a, **_k):
        raise OSError("the process cannot access the file because it is being used by another process")

    monkeypatch.setattr(_os, "replace", refuse)
    for i in range(400):
        latency.record(home, "post_tool", __import__("time").perf_counter(), "x%d" % i)
    size = (home / "latency.log").stat().st_size
    assert size <= 4_000 + 200, f"log grew to {size} bytes past its cap even though the trim ran"
