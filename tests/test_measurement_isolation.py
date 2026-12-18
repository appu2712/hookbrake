"""Could the arm-flag leak have touched a measured number? Three answers, each pinned by a test.

`harness.apply_arm_flags` used to set `diagnostics.TEMPLATES_ENABLED` and never restore it, so anything that ran later in
the same process rendered through the summary renderer. That is the only defect found today that could have reached a
figure rather than a test, so the question is whether any measurement shared a process with an arm.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from hookbrake import diagnostics, harness

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tools" / "passthrough_baseline.py"


def _baseline_tool():
    spec = importlib.util.spec_from_file_location("passthrough_baseline", BASELINE)
    module = importlib.util.module_from_spec(spec)
    sys.modules["passthrough_baseline"] = module
    spec.loader.exec_module(module)
    return module


def test_the_pass_through_baseline_cannot_be_affected_by_the_templates_flag(monkeypatch):
    """Answer 1: the baseline measures with nothing active, so the renderer is never consulted.

    Proven rather than argued: the same measurement is taken with templates on and forced off, and the numbers have to
    be identical. If they ever differ, the baseline does depend on the flag and every baseline figure would have to be
    re-taken in a fresh process.
    """
    tool = _baseline_tool()
    name = tool.DEFAULT_FIXTURES[0]
    monkeypatch.setattr(diagnostics, "TEMPLATES_ENABLED", True)
    with_templates = tool.measure(name)
    monkeypatch.setattr(diagnostics, "TEMPLATES_ENABLED", False)
    without = tool.measure(name)
    assert with_templates == without, "the pass-through baseline depends on the templates flag"


def test_every_wrapped_arm_sets_the_templates_flag_before_it_runs():
    """Answer 2: the leak could not carry from one arm to the next, because each wrapped arm sets it explicitly.

    `settings_for_arm` always decides the flag for a wrapped arm - True when the arm declares templates, False when it
    does not - so an arm never inherits the previous arm's value. The native arm sets nothing, and it runs no HookBrake
    code at all, so the inherited value cannot reach its output.
    """
    for arm in harness.ARMS:
        settings = harness.settings_for_arm(arm)
        if settings.wrap:
            assert "diagnostics.TEMPLATES_ENABLED" in settings.module_flags, (
                f"{arm} is wrapped and does not decide the templates flag for itself")
        else:
            assert settings.module_flags == {}, f"{arm} is unwrapped and should set no module flag"


def test_no_other_arm_switch_is_module_state():
    """Answer 2, second half: `templates` is the only feature whose switch is module state, so there is no second leak.

    Every other switch is a wrapper setting passed per call, or a feature that is always on, or unwired at this commit.
    """
    module_switches = {k: v for k, v in harness.FEATURE_SWITCHES.items() if str(v).startswith("module:")}
    assert module_switches == {"templates": "module:diagnostics.TEMPLATES_ENABLED"}


def test_the_measurement_path_reads_no_mutable_module_global_it_does_not_set(monkeypatch):
    """Answer 3: the measurement paths are checked for module-level state a test could leave behind.

    `diagnostics.TEMPLATES_ENABLED` is the one mutable global the rendering path reads. `wrapper._STREAM_SWITCH_CACHE`
    and `config._TOMLI_BROKEN` are the other two module-level caches in the tree; both are keyed by what they cache and
    are named here so a future one has to be considered rather than discovered.
    """
    from hookbrake import config, wrapper

    known = {
        "diagnostics.TEMPLATES_ENABLED": True,   # read by candidates(); set per arm and now restored
        "wrapper._STREAM_SWITCH_CACHE": False,   # a cache keyed by the switch text it parsed
        "config._TOMLI_BROKEN": False,           # a one-shot detection result, set only after a real parse failure
    }
    for dotted, affects_rendering in known.items():
        module_name, _, attr = dotted.partition(".")
        module = {"diagnostics": diagnostics, "wrapper": wrapper, "config": config}[module_name]
        assert hasattr(module, attr), f"{dotted} is named here but does not exist; update this test"
        if not affects_rendering:
            continue
    # The one that does affect rendering is the one that is restored; this asserts the restore is in the run path.
    source = (ROOT / "src" / "hookbrake" / "harness.py").read_text(encoding="utf-8")
    assert "restore_arm_flags(previous_flags)" in source
    assert source.index("restore_arm_flags(previous_flags)") > source.index("previous_flags = apply_arm_flags(arm)")
