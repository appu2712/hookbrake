"""A feature that crashes is skipped, recorded, and - when asked - re-raised.

The extended firewall used to swallow its own exception into a line of stderr. The command still went on, which is
right, but nothing kept the fact that the guard had stopped running: the next reader, and `hookbrake doctor`, saw a
feature that was on and working.
"""

import json
import os
from unittest import mock

import pytest

from hookbrake import firewall, firewall_ext
from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig


def _event(cmd):
    return HookEvent(HarnessType.CLAUDE, "pre_tool", "s", "Bash", {"command": cmd})


def test_a_crashing_extended_rule_is_recorded_and_the_command_still_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    with mock.patch.object(firewall_ext, "check_extended", side_effect=RuntimeError("boom")):
        result = firewall.check_pre_tool_firewall(_event("ls -la"), HookBrakeConfig())
    assert result.allowed, "a feature crash must not block the command"
    record = json.loads((tmp_path / "feature-errors.json").read_text())
    assert record["firewall-ext"]["n"] == 1
    assert record["firewall-ext"]["error"] == "RuntimeError"


def test_the_same_crash_twice_counts_twice(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    with mock.patch.object(firewall_ext, "check_extended", side_effect=RuntimeError("boom")):
        firewall.check_pre_tool_firewall(_event("ls"), HookBrakeConfig())
        firewall.check_pre_tool_firewall(_event("ls"), HookBrakeConfig())
    assert json.loads((tmp_path / "feature-errors.json").read_text())["firewall-ext"]["n"] == 2


def test_the_crash_can_be_made_to_raise_so_a_test_can_see_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setenv("HOOKBRAKE_FEATURE_ERRORS", "raise")
    with mock.patch.object(firewall_ext, "check_extended", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            firewall.check_pre_tool_firewall(_event("ls"), HookBrakeConfig())
