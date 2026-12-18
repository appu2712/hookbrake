"""v4f/v4g digest gates and explicit switches (PREDICTION-V4G)."""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

from hookbrake.config import HookBrakeConfig
from hookbrake.wrapper import run_wrapped_command


def _run_spew(tmp_path, chars, env_extra=None, threshold=12000):
    script = tmp_path / "spew.py"
    script.write_text("import sys; sys.stdout.write('x' * %d)" % chars)
    env = {"HOOKBRAKE_WRAP_MODE": "stream"}
    env.update(env_extra or {})
    cfg = HookBrakeConfig(home_dir=tmp_path / "hb")
    cfg.compact_threshold_chars = threshold
    out = io.StringIO()
    with mock.patch.dict(os.environ, env):
        with mock.patch.object(sys, "stdout", out):
            code = run_wrapped_command([sys.executable, str(script)], cwd=str(tmp_path), config=cfg)
    assert code == 0
    return out.getvalue()


def _run_blob(tmp_path, blob, env_extra=None, threshold=12000):
    script = tmp_path / "spew.py"
    script.write_text("import sys; sys.stdout.write(%r)" % blob)
    env = {"HOOKBRAKE_WRAP_MODE": "stream"}
    env.update(env_extra or {})
    cfg = HookBrakeConfig(home_dir=tmp_path / "hb")
    cfg.compact_threshold_chars = threshold
    out = io.StringIO()
    with mock.patch.dict(os.environ, env):
        with mock.patch.object(sys, "stdout", out):
            code = run_wrapped_command([sys.executable, str(script)], cwd=str(tmp_path), config=cfg)
    assert code == 0
    return out.getvalue()


@pytest.fixture(autouse=True)
def _clear_switch_cache():
    from hookbrake import wrapper
    wrapper._STREAM_SWITCH_CACHE.clear()
    yield
    wrapper._STREAM_SWITCH_CACHE.clear()


def test_passthrough_under_cutoff(tmp_path):
    out = _run_spew(tmp_path, 5000)
    assert out == "x" * 5000


def test_profit_gate_engages_on_compressible(tmp_path):
    out = _run_spew(tmp_path, 30000)
    assert "[hookbrake:" in out and len(out) < 30000


def test_profit_gate_engages_when_digest_smaller(tmp_path):
    # head_tail digest of even random data is strictly smaller, so profit engages;
    # the incompressible-passthrough note in PREDICTION-V4G is validated against
    # captured earlier-v4g run artifacts before any counted run.
    import random
    random.seed(7)
    blob = "".join(random.choice("abcdefghij0123456789") for _ in range(26000))
    out = _run_blob(tmp_path, blob)
    assert "[hookbrake:" in out and len(out) < 26000


def test_digest_off_never_compacts(tmp_path):
    out = _run_spew(tmp_path, 30000, {"HOOKBRAKE_STREAM_DIGEST": "off"})
    assert out == "x" * 30000


def test_gate_none_never_compacts(tmp_path):
    out = _run_spew(tmp_path, 30000, {"HOOKBRAKE_DIGEST_GATE": "none"})
    assert out == "x" * 30000


def test_size2x_gate_holds_small_outputs(tmp_path):
    out = _run_spew(tmp_path, 20000, {"HOOKBRAKE_DIGEST_GATE": "size2x"})  # 20k < 2x12k
    assert "x" * 20000 in out and "compacted" not in out


def test_size2x_gate_engages_big_outputs(tmp_path):
    out = _run_spew(tmp_path, 40000, {"HOOKBRAKE_DIGEST_GATE": "size2x"})  # 40k >= 2x12k
    assert "[hookbrake:" in out and len(out) < 40000


def test_invalid_gate_falls_back_to_profit(tmp_path):
    out = _run_spew(tmp_path, 30000, {"HOOKBRAKE_DIGEST_GATE": "bogus"})
    assert "[hookbrake:" in out and len(out) < 30000


def test_switches_evidence_file_written(tmp_path):
    _run_spew(tmp_path, 30000)
    files = list((tmp_path / "hb").glob("switches-*.json"))
    assert files, "switches-*.json missing"
    rec = json.loads(files[0].read_text(encoding="utf-8"))
    # schema matches the original v4g's per-run evidence files
    assert rec["wrap_mode"] == "stream" and rec["compact_threshold_chars"] == 12000
    assert rec["stream_digest"] is True and rec["digest_gate"] == "profit"
    assert rec["yield_hint"] is False and rec["command_aware_compaction"] is True
    assert rec["session_id"] in files[0].name


def test_toml_switch_read(tmp_path):
    (tmp_path / "hookbrake.toml").write_text('digest_gate = "none"\n')
    out = _run_spew(tmp_path, 30000)
    assert out == "x" * 30000


def test_env_beats_toml(tmp_path):
    (tmp_path / "hookbrake.toml").write_text('digest_gate = "none"\n')
    out = _run_spew(tmp_path, 30000, {"HOOKBRAKE_DIGEST_GATE": "profit"})
    assert "[hookbrake:" in out
