"""Item one: with nothing active, HookBrake adds nothing. Proven, not argued.

The tool is `tools/passthrough_baseline.py`; this test runs it over every fixture in both "nothing active"
configurations and requires a zero result. A fixture that changes under pass-through is a defect: it means the
product alters output it has decided not to touch, and every saving measured afterwards is against the wrong number.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "passthrough_baseline.py"


def _tool():
    spec = importlib.util.spec_from_file_location("passthrough_baseline", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["passthrough_baseline"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def baseline():
    return _tool()


def test_every_fixture_passes_through_byte_identically(baseline):
    failures = []
    for name in baseline.DEFAULT_FIXTURES:
        result = baseline.measure(name)
        for label in ("disabled", "under"):
            row = result[label]
            if row["delta"] != 0 or not row["byte_identical"]:
                failures.append((name, label, row["delta"]))
            if row["pointer_lines"] or row["notice_lines"]:
                failures.append((name, label, "pointer or notice added"))
            if row["provider_usage_rows"]:
                failures.append((name, label, "provider usage recorded"))
    assert not failures, failures[:5]


def test_the_tool_exits_zero_and_says_so(baseline):
    assert baseline.main([]) == 0


def test_no_compaction_means_no_pointer_and_no_notice(baseline):
    """A pointer line is an addition even when it is small: with nothing active the model must see only the command's
    own output."""
    result = baseline.measure("noisy_pytest_1fail59pass.txt")
    for label in ("disabled", "under"):
        assert result[label]["pointer_lines"] == 0
        assert result[label]["notice_lines"] == 0
        assert result[label]["delta"] == 0
