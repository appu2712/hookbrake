"""Fourth directive, section 2 on the streaming path: the tail is decided, not appended.

Kept in its own module so the same file can be run against the pre-change revision (b861869) and against the
change: the tests are the acceptance for the streaming half of section 2, and they have to fail before it.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
# ------------------------------------------------------------------ section 2 on the streaming path

def _stream_run(tmp_path, monkeypatch, capsys, *, log: str, prefetch_block=None, threshold: int = 8_000):
    """Run the wrap path in stream mode against a fixture log, with an optional prefetch addition."""
    import os

    from hookbrake import config as hbconfig, state, wrapper

    cfg = hbconfig.HookBrakeConfig()
    cfg.home_dir = tmp_path / "hbhome"
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    cfg.compact_threshold_chars = threshold
    cfg.prefetch_definitions = prefetch_block is not None
    if prefetch_block is not None:
        monkeypatch.setattr(wrapper.prefetch, "prefetch_block", lambda *a, **k: prefetch_block)
    monkeypatch.setattr(wrapper, "load_config", lambda *a, **k: cfg)
    monkeypatch.setattr(wrapper, "StateStore", lambda path: state.StateStore(path))
    monkeypatch.setenv("HOOKBRAKE_WRAP_MODE", "stream")
    payload = tmp_path / "payload.log"
    payload.write_text(log, encoding="utf-8")
    script = tmp_path / "emit.py"
    script.write_text("import pathlib, sys\nsys.stdout.buffer.write(pathlib.Path(%r).read_bytes())\n" % str(payload),
                      encoding="utf-8")
    rc = wrapper.run_wrapped_command(cmd=[sys.executable, str(script)], session_id="sess-4th",
                                     compact=True, redact=False, threshold=None)
    return rc, capsys.readouterr().out


def _big_log(rounds: int = 6) -> str:
    body = []
    for i in range(200):
        body.append("tests/test_mod.py::%d FAILED" % i)
        body.append("E   assert %d == %d" % (i, i + 1))
    return "=== test session starts ===\n" + "\n".join(body * rounds) + "\n"


def test_streaming_tail_is_selected_and_an_unprofitable_addition_is_not_emitted(tmp_path, monkeypatch, capsys):
    """An addition that costs more than the tail saves must not reach the wire, and the tail must not grow.

    The prefix is already flushed when the decision happens, so this is the case where a post-selection append
    could not be retracted even in principle.
    """
    log = _big_log()
    huge = "\n[hookbrake: matched definitions inline]\n" + ("def f():\n    return 1\n" * 4000)
    rc, out = _stream_run(tmp_path, monkeypatch, capsys, log=log, prefetch_block=huge)
    assert rc == 0
    assert "matched definitions inline" not in out
    assert len(out) <= len(log) + 200, "an unprofitable addition still made the emission larger than the output"


def test_streaming_tail_with_a_small_addition_still_saves(tmp_path, monkeypatch, capsys):
    """Control: the same path with an addition that fits keeps the digest and stays under the raw length."""
    log = _big_log()
    rc, out = _stream_run(tmp_path, monkeypatch, capsys, log=log,
                          prefetch_block="\n[hookbrake: def f() -> int]")
    assert rc == 0
    assert len(out) < len(log)
