"""B1 rework: complete candidates, a decision after them, five numbers, signed net, and rejection.

The buffered path is covered here. The streaming path has the same candidate-and-reject logic in
`_run_stream`, but its acceptance test is not written yet: with the cutoff pinned low the addition is still
admitted inside the tail's own saving, so the fixture needs to make the tail's saving smaller than the addition
before the test can distinguish the two behaviours. That is recorded as open, not assumed to work.

Part 2 (an addition that flips a profitable candidate to unprofitable must be rejected, and the streaming path
deciding on its own tail) is not landed yet: those two tests live in the audit workspace as
`wip_b1_candidates.py` and are the acceptance for the next change.

Audit finding B1 was only partly closed by `e2cd3af` (character accounting after the additions). These tests pin
the stronger property the review asked for: every optional addition is part of a candidate that is built before
the decision, a candidate that the additions make unprofitable is rejected, the recorded saving is signed, and the
streaming path decides on its own tail rather than borrowing the buffered path's answer.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import config as hbconfig, prefetch, state, wrapper  # noqa: E402


def _cfg(tmp_path: Path, **kw) -> hbconfig.HookBrakeConfig:
    cfg = hbconfig.HookBrakeConfig(**kw)
    cfg.home_dir = tmp_path / "hbhome"
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    return cfg


def _failing_log(rounds: int = 3) -> str:
    body = []
    for i in range(150):
        body.append(f"tests/test_mod.py::{i} FAILED")
        body.append(f"E   assert {i} == {i + 1}")
    return "\n".join(["=== test session starts ==="] + body * rounds + [
        "short test summary info",
        "FAILED tests/test_mod.py::test_alpha - AssertionError: assert 1 == 2",
        "= 1 failed, 149 passed in 1.20s =",
    ]) + "\n"


def _rows(home: Path):
    with sqlite3.connect(str(home / "state.db")) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM metrics ORDER BY id")]


def _run(tmp_path, monkeypatch, capsys, *, log: str, prefetch_block: str | None, **cfg_kw):
    cfg = _cfg(tmp_path, **cfg_kw)
    if prefetch_block is not None:
        monkeypatch.setattr(wrapper.prefetch, "prefetch_block", lambda *a, **k: prefetch_block)
    monkeypatch.setattr(wrapper, "load_config", lambda *a, **k: cfg)
    monkeypatch.setattr(wrapper, "StateStore", lambda path: state.StateStore(path))
    # The payload lives in a file and a tiny script prints it, so the wrapped command line stays trivial and the
    # firewall is not asked to judge the fixture text.
    payload = tmp_path / "payload.log"
    payload.write_bytes((log).encode("utf-8"))
    script = tmp_path / "emit.py"
    script.write_text("import pathlib, sys\nsys.stdout.buffer.write(pathlib.Path(%r).read_bytes())\nsys.exit(1)\n"
                      % str(payload), encoding="utf-8")
    rc = wrapper.run_wrapped_command(
        cmd=[sys.executable, str(script)],
        session_id="sess-b1", compact=True, redact=True, threshold=None,
    )
    return rc, capsys.readouterr().out, cfg


def test_five_numbers_are_recorded_separately(tmp_path, monkeypatch, capsys):
    log = _failing_log()
    rc, emitted, cfg = _run(tmp_path, monkeypatch, capsys, log=log, prefetch_block=None)
    assert rc == 1
    rows = [r for r in _rows(cfg.home_dir) if r["event_type"] == "post_processed"]
    assert len(rows) == 1
    r = rows[0]
    assert r["gross_chars"] > 0
    assert r["overhead_chars"] == 0
    assert r["chars_saved"] == len(log) - len(emitted)  # signed net, measured on what was printed
    assert r["est_tokens_saved"] > 0
    assert r["provider_usage_tokens"] is None  # unknown here, never zero
    assert r["decision"].startswith("accepted:")


def test_an_addition_that_makes_the_candidate_unprofitable_is_rejected(tmp_path, monkeypatch, capsys):
    """An addition several times the whole output must be rejected, the baseline emitted byte-identically, and the
    rejection recorded with its signed (negative) net."""
    log = ("FAILED tests/test_a.py::test_x - AssertionError\n" * 30) + ("padding line\n" * 60)
    huge = "\n[hookbrake: matched definitions inline]\n" + ("def f():\n    return 1\n" * 600)
    assert len(huge) > 5 * len(log)
    # No compaction in this fixture (the default 10,000-char digest floor leaves a 2.7k output untouched), so the
    # addition is the only candidate and rejecting it means the original is what the model gets.
    rc, emitted, cfg = _run(tmp_path, monkeypatch, capsys, log=log, prefetch_block=huge,
                            prefetch_definitions=True)
    assert prefetch.MARKER not in emitted
    assert emitted == log, "a rejection must emit the original byte for byte"
    rows = _rows(cfg.home_dir)
    rejected = [r for r in rows if r["event_type"] == "optimization_rejected"]
    assert rejected, rows
    add = [r for r in rejected if r["decision"].endswith("additions")]
    assert add, rejected
    assert add[0]["chars_saved"] < 0, add[0]
    assert add[0]["overhead_chars"] > 0
    assert add[0]["provider_usage_tokens"] is None
