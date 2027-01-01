"""Emission invariants for the streaming and hold paths.

The property under test is one sentence: the bytes the model receives are the payload the wrapper
reports, exactly once each. Every optional addition is charged against the tail it ships with, the
already-visible prefix is never re-emitted, and nothing the command produced is dropped.

Written before the fix, so the tests are expected to fail on the unmodified code for the reasons the
audit recorded:

* the streaming path digests the whole buffer and appends it after the bytes already streamed, so the
  prefix is emitted twice;
* the streaming path sets `crossed` independently of the branch that consumes it, so with compaction
  disabled the held remainder is never written and only the marker reaches the model;
* the recorded saving subtracts the streamed bytes but the emitted tail still covers them, so the
  number and the bytes on the wire disagree.

The hold path is covered by the same invariant rather than by inspection, because "the buffered path
cannot do this" was also the assumption the streaming path was supposed to satisfy.
"""
from __future__ import annotations

import io
import os
import sqlite3
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import wrapper  # noqa: E402

import test_stream_invariants as test_module  # noqa: E402  (the module _run resolves _cfg through)
from hookbrake.config import HookBrakeConfig  # noqa: E402

TOKEN = "UNIQUEPREFIXTOKEN"
MARKER = "output exceeded"


def _cfg(tmp_path: Path, threshold: int) -> HookBrakeConfig:
    cfg = HookBrakeConfig(home_dir=tmp_path / "hb")
    cfg.compact_threshold_chars = threshold
    cfg.prefetch_definitions = False
    return cfg


def _emit_script(tmp_path: Path, *parts: str, pause: float = 0.2) -> str:
    """A child that writes each part to stdout as its own flushed write, pausing between them.

    Written to a file rather than passed with -c: the command guard treats a very large inline
    program as a hostile command, and the fixture needs the size, not the inline form.
    """
    paths = []
    for i, part in enumerate(parts):
        f = tmp_path / f"part{i}.txt"
        f.write_bytes(part.encode('utf-8'))
        paths.append(str(f))
    body = ["import pathlib, sys, time"]
    for i, path in enumerate(paths):
        if i:
            body.append(f"time.sleep({pause})")
        body.append(f"sys.stdout.buffer.write(pathlib.Path({path!r}).read_bytes())")
        body.append("sys.stdout.flush()")
    script = tmp_path / "emit.py"
    script.write_text("\n".join(body) + "\n")
    return str(script)


def _run(tmp_path: Path, *, mode: str, compact: bool, script: str, threshold: int):
    cfg = _cfg(tmp_path, threshold)
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": mode}):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = wrapper.run_wrapped_command(
                [sys.executable, script], session_id="s1", cwd=str(tmp_path),
                compact=compact, config=cfg)
    return code, out.getvalue(), err.getvalue(), cfg


def _metrics(cfg: HookBrakeConfig):
    with sqlite3.connect(str(cfg.db_path)) as conn:
        conn.row_factory = sqlite3.Row
        # The decision record is written after the accounting row and carries the signed net in its JSON rather than a
        # character count, so these assertions name the row they mean instead of taking the last one written.
        return [dict(r) for r in conn.execute("SELECT * FROM metrics ORDER BY id")
                if r["event_type"] == "post_processed"]


def _single_chunk(total: int = 40_000) -> str:
    """A failing-test log big enough to cross any cutoff used here, written in one write.

    It carries passing lines as well as failures because the digest-worth rule (compactor.digest_is_worth_it: save
    2,000 characters and be at most half the file) needs a production-representative ratio. A log of nothing but 900
    failures digests to most of itself, the rule passes it through, and the stream-cutoff tests then measure a
    pass-through instead of the cutoff.
    """
    body = ("".join(f"tests/test_mod.py::test_ok_{i} PASSED\n" for i in range(1500))
            + "".join(f"tests/test_mod.py::{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(900)))
    assert len(body) >= total
    return body


def _two_chunks() -> str:
    """First write is larger than the stream carry, so part of it is flushed before the cutoff.

    That is what puts bytes on the wire before the decision, which is the only state in which a
    prefix can be re-emitted or a tail can be charged against the wrong baseline.
    """
    # The passing lines go at the END of the second write, for the same reason as _single_chunk: a log of nothing but
    # failures digests to most of itself, the digest-worth rule passes it through, and the stream still emits its cutoff
    # marker - so the output ends up longer than the raw log. They go after the failures so the first write still
    # overruns the stream carry with the token at its start, which is the state this test exists to create.
    first = TOKEN + "\n" + "".join(f"tests/a.py::{i} FAILED\n" for i in range(400))
    second = ("".join(f"tests/b.py::{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(700))
              + "".join(f"tests/b.py::test_ok_{i} PASSED\n" for i in range(1500)))
    return first, second


# ---------------------------------------------------------------- streaming path


def test_stream_no_compaction_is_byte_identical_passthrough(tmp_path):
    """With compaction off, streaming must be a passthrough: same bytes, nothing dropped."""
    raw = _single_chunk()
    script = _emit_script(tmp_path, raw)
    code, out, _, _ = _run(tmp_path, mode="stream", compact=False, script=script, threshold=5_000)
    assert code == 0
    assert out == raw, (
        f"compaction-off stream emitted {len(out)} chars for a {len(raw)}-char output "
        f"(marker present: {MARKER in out})")


def test_stream_crossed_prefix_is_emitted_exactly_once(tmp_path):
    """Once bytes are on the wire, the tail must not summarise them again."""
    first, second = _two_chunks()
    script = _emit_script(tmp_path, first, second)
    raw = first + second
    code, out, _, _ = _run(tmp_path, mode="stream", compact=True, script=script, threshold=12_000)
    assert code == 0
    assert MARKER in out
    assert out.count(TOKEN) == 1, f"prefix emitted {out.count(TOKEN)} times"
    assert TOKEN not in out.split(MARKER, 1)[1], "held tail re-emits the already-streamed prefix"
    assert len(out) <= len(raw)


def test_stream_recorded_saving_matches_bytes_on_the_wire(tmp_path):
    """The recorded number is the difference between what came out and what the command produced."""
    first, second = _two_chunks()
    script = _emit_script(tmp_path, first, second)
    raw = first + second
    code, out, _, cfg = _run(tmp_path, mode="stream", compact=True, script=script, threshold=12_000)
    assert code == 0
    rows = _metrics(cfg)
    assert rows, "no metric recorded for a streamed decision"
    recorded = rows[-1]["chars_saved"]
    on_the_wire = len(raw) - len(out)
    assert recorded == on_the_wire, f"recorded {recorded}, wire {on_the_wire}"


_ORIG_CFG = _cfg


def _floor_cfg(tmp_path, threshold):
    """A config whose digest floor is above the held tail, so the tail passes through.

    The floor is the case a real session hits: a tail small enough that a digest of it cannot earn its keep. Before the
    cutoff note was attached to the digest it announced, this path emitted the note over a pass-through and the output
    came out 166 characters longer than the raw log.
    """
    cfg = _ORIG_CFG(tmp_path, threshold)   # the module-level _cfg is patched to this function while it runs
    cfg.compact_min_input_chars = 20_000
    return cfg


def test_stream_refused_digest_is_byte_identical_passthrough(tmp_path):
    """A digest the rules refuse must leave the wire exactly as the command left it."""
    raw = "".join(f"line {i} of ordinary output\n" for i in range(500))
    script = _emit_script(tmp_path, raw)
    with mock.patch.object(test_module, "_cfg", _floor_cfg):
        code, out, _, _ = _run(tmp_path, mode="stream", compact=True, script=script, threshold=12_000)
    assert code == 0
    assert out == raw, (f"pass-through emitted {len(out)} chars for a {len(raw)}-char log "
                        f"(marker present: {MARKER in out})")
    assert MARKER not in out


def test_stream_many_failure_passthrough_does_not_grow(tmp_path):
    """The same, on the shape the audit found: a log of nothing but failures, under the floor."""
    raw = "".join(f"tests/test_mod.py::{i} FAILED\nE   assert {i} == {i + 1}\n" for i in range(300))
    assert len(raw) < 20_000, "the fixture must sit under the digest floor, or it is not a pass-through"
    script = _emit_script(tmp_path, raw)
    with mock.patch.object(test_module, "_cfg", _floor_cfg):
        code, out, _, _ = _run(tmp_path, mode="stream", compact=True, script=script, threshold=12_000)
    assert code == 0
    assert out == raw, (f"pass-through emitted {len(out)} chars for a {len(raw)}-char log "
                        f"(marker present: {MARKER in out})")
    assert MARKER not in out


def test_stream_under_cutoff_stays_byte_identical(tmp_path):
    """Control: no crossing, no marker, no change."""
    raw = "hello\nworld\n"
    code, out, _, _ = _run(tmp_path, mode="stream", compact=True,
                          script=_emit_script(tmp_path, raw), threshold=12_000)
    assert code == 0
    assert out == raw


# ---------------------------------------------------------------- hold path


def test_hold_no_compaction_is_byte_identical_passthrough(tmp_path):
    raw = _single_chunk()
    code, out, _, _ = _run(tmp_path, mode="hold", compact=False,
                          script=_emit_script(tmp_path, raw), threshold=5_000)
    assert code == 0
    assert out == raw, f"compaction-off hold emitted {len(out)} chars for a {len(raw)}-char output"


def test_hold_payload_emitted_exactly_once(tmp_path):
    raw = _single_chunk()
    code, out, _, cfg = _run(tmp_path, mode="hold", compact=True,
                            script=_emit_script(tmp_path, raw), threshold=5_000)
    assert code == 0
    assert len(out) <= len(raw)
    rows = _metrics(cfg)
    if rows:
        assert rows[-1]["chars_saved"] == len(raw) - len(out)
