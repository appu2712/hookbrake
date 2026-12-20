"""Tests for the user-friendly config surface: configui module + `hookbrake features/config` CLI."""
from __future__ import annotations

import os

import pytest

from hookbrake import cli
from hookbrake.config import load_config
from hookbrake import configui


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hbhome"))
    return tmp_path / "hbhome"


def test_set_writes_and_loads(home):
    cfg = load_config()
    configui.set_value(cfg, "project_budget_enabled", True)
    configui.set_value(cfg, "project_token_budget", 5000)
    cfg2 = load_config()
    assert cfg2.project_budget_enabled is True
    assert cfg2.project_token_budget == 5000
    assert (home / "config.toml").exists()


def test_set_replaces_existing_line(home):
    cfg = load_config()
    configui.set_value(cfg, "session_max_steps", 50)
    configui.set_value(cfg, "session_max_steps", 75)
    text = (home / "config.toml").read_text(encoding='utf-8')
    assert text.count("session_max_steps") == 1
    assert load_config().session_max_steps == 75


def test_unset_restores_default(home):
    cfg = load_config()
    configui.set_value(cfg, "secret_scan", True)
    assert load_config().secret_scan is True
    _, removed = configui.unset_value(load_config(), "secret_scan")
    assert removed is True
    assert load_config().secret_scan is False
    _, removed2 = configui.unset_value(load_config(), "secret_scan")
    assert removed2 is False


def test_unknown_key_suggests(home):
    with pytest.raises(configui.ConfigUIError) as exc:
        configui.parse_value("project_bugdet_enabled", "on")
    assert "project_budget_enabled" in str(exc.value)


def test_bad_bool_rejected(home):
    with pytest.raises(configui.ConfigUIError):
        configui.parse_value("caps_enabled", "maybe")


def test_bad_int_rejected(home):
    with pytest.raises(configui.ConfigUIError):
        configui.parse_value("session_max_steps", "fifty")
    with pytest.raises(configui.ConfigUIError):
        configui.parse_value("budget_scan_interval_secs", "0")  # minimum is 1
    assert configui.parse_value("action_log_max_bytes", "0") == 0  # 0 = off is valid there


def test_features_table_lists_all(home):
    table = configui.features_table(load_config())
    for name, _, _ in configui.FEATURE_INFO:
        assert name in table
    assert "budget" in table and "caps" in table and "secret-scan" in table


def test_enable_disable_feature(home):
    cfg = load_config()
    configui.enable_feature(cfg, "budget", True)
    assert load_config().project_budget_enabled is True
    configui.enable_feature(load_config(), "budget", False)
    assert load_config().project_budget_enabled is False


def test_enable_command_only_feature_rejected(home):
    with pytest.raises(configui.ConfigUIError):
        configui.enable_feature(load_config(), "reasoning", True)


def test_enable_unknown_feature_lists_names(home):
    with pytest.raises(configui.ConfigUIError) as exc:
        configui.enable_feature(load_config(), "nope", True)
    assert "caps" in str(exc.value)


def test_cli_config_set_get(home, capsys):
    assert cli.main(["config", "set", "budget_scan_interval_secs", "30"]) == 0
    out = capsys.readouterr().out
    assert "budget_scan_interval_secs = 30" in out
    assert cli.main(["config", "get", "budget_scan_interval_secs"]) == 0
    assert "30" in capsys.readouterr().out


def test_cli_config_error_is_friendly(home, capsys):
    assert cli.main(["config", "set", "nonsense_key", "1"]) == 1
    err = capsys.readouterr().err
    assert "unknown setting" in err
    assert "config list" in err


def test_cli_features_list_and_enable(home, capsys):
    assert cli.main(["features", "list"]) == 0
    out = capsys.readouterr().out
    assert "Optional features" in out and "budget" in out
    assert cli.main(["features", "enable", "budget"]) == 0
    assert "enabled" in capsys.readouterr().out
    assert load_config().project_budget_enabled is True
