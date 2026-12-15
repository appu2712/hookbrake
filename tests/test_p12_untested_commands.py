"""P12: the three commands the generated matrix found with no behavioural test.

`features disable`, `config unset` and `setup` were listed by tools/build_p12_matrix.py as NO TEST. These are their
acceptance tests: the roundtrip each one promises, through the real entry point.
"""
from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import cli  # noqa: E402
from hookbrake.config import load_config  # noqa: E402


def _run(argv, home):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)}), \
            redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _cfg(home):
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)}):
        return load_config()


def test_config_unset_restores_the_built_in_default(tmp_path):
    code, _out, err = _run(["config", "set", "compact_threshold_chars", "4000"], tmp_path)
    assert code == 0, err
    assert _cfg(tmp_path).compact_threshold_chars == 4000
    code, _out, err = _run(["config", "unset", "compact_threshold_chars"], tmp_path)
    assert code == 0, err
    assert _cfg(tmp_path).compact_threshold_chars == 2500, "unset did not restore the default"


def test_features_disable_turns_a_feature_back_off(tmp_path):
    code, _out, err = _run(["features", "enable", "caps"], tmp_path)
    assert code == 0, err
    assert _cfg(tmp_path).session_caps_enabled is True
    code, _out, err = _run(["features", "disable", "caps"], tmp_path)
    assert code == 0, err
    assert _cfg(tmp_path).session_caps_enabled is False
    code, out, _err = _run(["features", "list"], tmp_path)
    assert "caps" in out


def test_setup_with_a_preset_either_writes_or_says_what_it_needs(tmp_path):
    code, out, err = _run(["setup", "--preset", "minimal"], tmp_path)
    assert code == 0, (err + out)
    wrote = (tmp_path / "config.toml").exists()
    said = "preset" in (out + err).lower()
    assert wrote or said, "setup neither wrote a config nor reported a preset"


def test_an_unknown_config_key_is_refused(tmp_path):
    code, _out, err = _run(["config", "set", "not_a_real_key", "1"], tmp_path)
    assert code != 0
    assert "not_a_real_key" in (err + _out)
