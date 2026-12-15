"""P02 offline: arms that claim to differ must differ, and a no-op arm must be byte-identical to native.

The fifth directive's harness correction found four wrapped arms that were actually one arm. The check that catches
that is not a benchmark: it is resolving each arm's settings and comparing them, and comparing a no-op arm's bytes
with the unwrapped command's bytes. Both are offline and deterministic.

Nothing here measures tokens or cost. A pair that resolves identically is reported as such, not tuned until the
numbers look different.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import harness  # noqa: E402

CHILD = "import sys; sys.stdout.write('out\\n'); sys.stderr.write('err\\n'); sys.exit(0)"


# ---------------------------------------------------------------- the arms

def test_every_arm_resolves_to_settings():
    for name in harness.ARMS:
        sig = harness.arm_signature(name)
        assert isinstance(sig, tuple) and len(sig) == 6, f"{name} did not resolve to a settings signature"


def test_no_arm_pair_collapses_without_a_declared_reason():
    """The regression this file exists for: an undeclared collapse is a falsely differentiated harness."""
    undeclared = harness.undeclared_collapses()
    assert undeclared == [], f"arms that resolve identically and are not declared: {undeclared}"


def test_the_declared_collapse_is_the_only_one_and_it_is_still_real():
    """The declared pair must still actually collapse. If it stops collapsing, the declaration is stale and must go."""
    pairs = {tuple(sorted(p)) for p in harness.collapsed_pairs()}
    declared = {tuple(sorted(p)) for p in harness.KNOWN_COLLAPSES}
    assert pairs == declared, f"collapses {pairs} versus declared {declared}"
    assert ("diagnostic-engine", "template-factoring") in pairs


def test_every_declared_collapse_carries_a_reason():
    for pair, reason in harness.KNOWN_COLLAPSES.items():
        assert isinstance(reason, str) and len(reason) > 30, f"{pair} has no usable reason"


def test_compare_refuses_two_arms_that_resolve_identically():
    a = harness.ArmResult(arm="diagnostic-engine", tasks=3, succeeded=3)
    b = harness.ArmResult(arm="template-factoring", tasks=3, succeeded=3)
    result = harness.compare(a, b)
    assert result["comparable"] is False
    assert "same settings" in result["reason"]


def test_compare_still_compares_two_arms_that_differ():
    a = harness.ArmResult(arm="native", tasks=3, succeeded=3, chars_emitted=300)
    b = harness.ArmResult(arm="hookbrake", tasks=3, succeeded=3, chars_emitted=150)
    result = harness.compare(a, b)
    assert result["comparable"] is True
    assert result["ratio"] == 0.5


# ---------------------------------------------------------------- the controls

def test_native_arm_has_no_hookbrake_code_in_the_path():
    assert harness.settings_for_arm("native").wrap is False
    assert harness.settings_for_arm("native").compact is False


def test_inert_arm_turns_compaction_and_redaction_off():
    inert = harness.settings_for_arm("inert-hooks")
    assert inert.wrap is True
    assert inert.compact is False, "an inert arm that compacts is not inert"
    assert inert.redact is False, "an inert arm that redacts is not inert"
    assert inert.config_overrides == {}


def test_the_no_op_arm_is_byte_identical_to_native(tmp_path):
    """The control the directive asks for: with every decision passing through, the bytes must not change."""
    import io
    from contextlib import redirect_stderr, redirect_stdout
    from unittest import mock

    from hookbrake.config import HookBrakeConfig
    from hookbrake.wrapper import run_wrapped_command

    native = subprocess.run([sys.executable, "-c", CHILD], capture_output=True, timeout=30)

    cfg = HookBrakeConfig(home_dir=tmp_path)
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold", "HOOKBRAKE_DISABLE": ""}), \
            redirect_stdout(out), redirect_stderr(err):
        rc = run_wrapped_command([sys.executable, "-c", CHILD], session_id="inert", cwd=str(tmp_path),
                                 config=cfg, compact=False, redact=False)
    assert rc == native.returncode
    assert out.getvalue() == native.stdout.decode(), "the no-op arm changed stdout"
    assert err.getvalue() == native.stderr.decode(), "the no-op arm changed stderr"
