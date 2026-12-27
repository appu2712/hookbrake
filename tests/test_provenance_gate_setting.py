"""The provenance gate's mode is a setting a user can actually reach.

The gate is on by default and can stop a command, so the way out of it has to work. It did not: `provenance_gate` was a
field on the config object and `provenance.gate_mode()` read it, but the loader builds its known keys from the bool, int,
list and enum field lists and the key was in none of them, so `config.toml` warned "ignoring unknown key" and
`hookbrake config set provenance_gate warn` refused it as an unknown setting. The gate ran in `enforce` with no supported
way to change it.

These tests are the four ways a user reaches the setting, and each one fails on the parent commit.
"""
from __future__ import annotations

import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from hookbrake import cli, config, configui
from hookbrake.provenance import gate_mode


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "hb"
    h.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(h))
    return h


def test_config_set_accepts_the_gate_mode_and_it_reads_back(home):
    configui.set_value(config.load_config(), "provenance_gate", "warn")

    assert config.load_config().provenance_gate == "warn"


def test_a_config_file_with_the_gate_mode_loads_without_a_warning(home):
    (home / "config.toml").write_text('provenance_gate = "off"\n', encoding="utf-8")
    stderr = io.StringIO()

    with redirect_stderr(stderr):
        cfg = config.load_config()

    assert cfg.provenance_gate == "off"
    assert "unknown key" not in stderr.getvalue(), stderr.getvalue()


def test_the_loaded_mode_is_the_one_the_gate_uses(home):
    (home / "config.toml").write_text('provenance_gate = "warn"\n', encoding="utf-8")

    assert gate_mode(None) == "warn"


def test_an_invalid_mode_is_refused_rather_than_silently_enforced(home):
    # A typo must not become "enforce" without saying so: the strictest reading of an unknown value is the one a
    # user would least expect. The CLI goes through parse_value, which knows the enum's closed set.
    with pytest.raises(configui.ConfigUIError) as exc:
        configui.parse_value("provenance_gate", "enforced")

    assert "provenance_gate" in str(exc.value)
    assert "enforce" in str(exc.value), "the refusal has to name the values it accepts"


def test_the_cli_refuses_an_invalid_mode(home):
    code, _out, err = _run(["config", "set", "provenance_gate", "enforced"])

    assert code != 0
    assert "provenance_gate" in err
    assert config.load_config().provenance_gate == "enforce", "a refused value must not be written"


def test_the_cli_sets_the_mode(home):
    code, _out, err = _run(["config", "set", "provenance_gate", "warn"])

    assert code == 0, err
    assert config.load_config().provenance_gate == "warn"


def test_an_invalid_mode_in_a_file_is_a_config_error_not_a_warning(home):
    (home / "config.toml").write_text('provenance_gate = "enforced"\n', encoding="utf-8")

    with pytest.raises(config.ConfigError):
        config.load_config()


def test_features_lists_the_setting_with_its_choices(home):
    text = configui.SETTING_INFO.get("provenance_gate", "")

    assert "off" in text and "warn" in text and "enforce" in text


def test_every_enum_setting_has_a_plain_english_line(home):
    # The same rule the other settings follow, so a new enum cannot arrive undocumented.
    for key in config._ENUM_FIELDS:
        assert configui.SETTING_INFO.get(key), f"{key} has no description"
