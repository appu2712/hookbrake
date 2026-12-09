"""v3e: HOOKBRAKE_COMPACT_THRESHOLD_CHARS operator override - switchable and fail-safe."""
import os
import pytest
from hookbrake.config import load_config, HookBrakeConfig
from hookbrake import wrapper


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    monkeypatch.delenv("HOOKBRAKE_COMPACT_THRESHOLD_CHARS", raising=False)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    return tmp_path


def test_default_unchanged(clean_env):
    assert load_config(clean_env).compact_threshold_chars == 2500


def test_env_raises_threshold(clean_env, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_COMPACT_THRESHOLD_CHARS", "10000")
    assert load_config(clean_env).compact_threshold_chars == 10000


@pytest.mark.parametrize("bad", ["", "abc", "0", "-5", "12.5", " "])
def test_env_invalid_falls_back(clean_env, monkeypatch, bad):
    monkeypatch.setenv("HOOKBRAKE_COMPACT_THRESHOLD_CHARS", bad)
    assert load_config(clean_env).compact_threshold_chars == 2500


def _wrap_output(monkeypatch, tmp_path, threshold_env, output_text):
    if threshold_env is None:
        monkeypatch.delenv("HOOKBRAKE_COMPACT_THRESHOLD_CHARS", raising=False)
    else:
        monkeypatch.setenv("HOOKBRAKE_COMPACT_THRESHOLD_CHARS", threshold_env)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    from hookbrake.config import load_config
    cfg = load_config(tmp_path)
    return cfg


def test_small_log_passes_through_at_raised_threshold(clean_env, monkeypatch):
    # 5k digestable test log: compacted at default 2500, passed through at 10000.
    log = "FAIL test_a\n" + ("x" * 200 + "\n") * 24 + "5 failed, 40 passed\n"
    assert 4000 < len(log) < 6000
    cfg_default = _wrap_output(monkeypatch, clean_env, None, log)
    from hookbrake.compactor import compact_output, digestable_log
    assert digestable_log(log)
    comp_default = compact_output(log, threshold_chars=cfg_default.compact_threshold_chars,
                                  artifacts_dir=cfg_default.artifacts_dir)
    assert comp_default.was_compacted
    cfg_raised = _wrap_output(monkeypatch, clean_env, "10000", log)
    comp_raised = compact_output(log, threshold_chars=cfg_raised.compact_threshold_chars,
                                 artifacts_dir=cfg_raised.artifacts_dir)
    assert not comp_raised.was_compacted


def test_large_log_still_compacted_at_raised_threshold(clean_env, monkeypatch):
    # 30k digestable log: compacted at both default and 10000.
    log = "FAIL test_a\n" + ("y" * 400 + "\n") * 74 + "3 failed, 90 passed\n"
    assert len(log) > 20000
    cfg_raised = _wrap_output(monkeypatch, clean_env, "10000", log)
    from hookbrake.compactor import compact_output
    comp_raised = compact_output(log, threshold_chars=cfg_raised.compact_threshold_chars,
                                 artifacts_dir=cfg_raised.artifacts_dir)
    assert comp_raised.was_compacted
