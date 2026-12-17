"""Tests for the stage 1 probe's decision rule.

The rule produced tonight's FAIL, so it is tested rather than trusted: the three outcomes, and the boundary that an
unchanged inventory is non-discovery under the tested configuration, not universal host incompatibility.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("probe_stage1", ROOT / "tools" / "probe_stage1.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def test_no_init_event_is_inconclusive_not_fail():
    verdict, why = probe.classify(None)
    assert verdict == "INCONCLUSIVE"
    assert "no init event" in why


def test_unchanged_inventory_is_fail_and_says_non_discovery():
    verdict, why = probe.classify(["bash", "read_file", "call_mcp_tool"])
    assert verdict == "FAIL"
    assert "non-discovery" in why
    assert "universal incompatibility" in why


def test_one_of_our_tools_is_pass():
    for tool in probe.OUR_TOOLS:
        verdict, _ = probe.classify(["bash", tool])
        assert verdict == "PASS"


def test_empty_inventory_is_fail_not_inconclusive():
    verdict, _ = probe.classify([])
    assert verdict == "FAIL"


def test_the_rule_reads_our_four_tools_only():
    assert set(probe.OUR_TOOLS) == {"hookbrake_ask", "hookbrake_check_command", "hookbrake_redact_text",
                                    "hookbrake_retrieve"}


def test_a_lookalike_name_does_not_pass():
    verdict, _ = probe.classify(["hookbrake_check_command_v2", "mcp(hookbrake/hookbrake_ask)"])
    assert verdict == "FAIL"


def test_classify_is_pure():
    inventory = ["bash"]
    assert probe.classify(inventory) == probe.classify(inventory)
    assert inventory == ["bash"]


def test_a_used_work_directory_is_refused(tmp_path):
    (tmp_path / "evidence.json").write_text("{}")
    with pytest.raises(SystemExit, match="already holds a probe run"):
        probe.refuse_if_already_run(tmp_path)


def test_a_ledger_without_evidence_is_still_refused(tmp_path):
    (tmp_path / "probe.db").write_text("")
    with pytest.raises(SystemExit):
        probe.refuse_if_already_run(tmp_path)


def test_a_fresh_work_directory_is_allowed(tmp_path):
    probe.refuse_if_already_run(tmp_path)
