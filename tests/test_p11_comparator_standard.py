"""The comparator must be held to exactly the same standard as the controller.

This exists because of a measured defect: cohort 4's primary condition failed noninferiority by 110 characters, all of
it the omission statement the controller had to carry while the simple strategies in the harness were held only to the
looser `declared-class`. A comparison is only a comparison if both arms face the same rule, so the rule now lives in one
function and these tests prove both arms go through it.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import controller as ctl  # noqa: E402

_spec = importlib.util.spec_from_file_location("p11_eval", ROOT / "tools" / "p11_eval.py")
p11_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p11_eval)  # type: ignore[union-attr]

FIXTURES = ROOT / "tests" / "fixtures"
BUILD = "build_gcc_errors.txt"


def test_the_omission_statement_is_added_by_the_same_function_the_controller_uses(tmp_path):
    text = (FIXTURES / BUILD).read_text(encoding="utf-8")
    simple = p11_eval._simple("compactor", text, tmp_path, "declared-class-with-count")
    assert simple is not None and simple["verified"] is True
    assert "diagnostic facts left out" in simple["payload"], "the comparator must state its own omission"
    assert simple["payload"] != text


def test_the_looser_standard_still_does_not_pay_for_the_statement(tmp_path):
    """The two standards must differ in exactly this way, or the standard itself is not doing anything."""
    text = (FIXTURES / BUILD).read_text(encoding="utf-8")
    loose = p11_eval._simple("compactor", text, tmp_path, "declared-class")
    strict = p11_eval._simple("compactor", text, tmp_path, "declared-class-with-count")
    assert loose is not None and strict is not None
    assert len(strict["payload"]) > len(loose["payload"])
    assert "diagnostic facts left out" not in loose["payload"]


def test_the_stricter_standard_refuses_a_comparator_that_loses_facts(tmp_path):
    """Refused, and reported as refused rather than dropped: a dropped candidate makes the check look inert."""
    text = (FIXTURES / BUILD).read_text(encoding="utf-8")
    row = p11_eval._simple("compactor", text, tmp_path, "facts-preserved")
    assert row is not None and row["verified"] is False
    assert "refused by the standard" in row["note"]


def test_both_arms_produce_the_same_payload_for_the_same_strategy_and_standard(tmp_path):
    """If the two arms disagree on the same candidate, one of them is not applying the standard."""
    text = (FIXTURES / BUILD).read_text(encoding="utf-8")
    simple = p11_eval._simple("compactor", text, tmp_path, "declared-class-with-count")
    choice = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert choice.action == "choose" and choice.strategy == "compactor"
    assert simple["payload"] == choice.payload, "the comparator and the controller must emit the same bytes here"


def test_an_unreadable_count_declines_in_both_arms(tmp_path):
    payload = "x" * 100
    adjusted, reason, stated = ctl.apply_safety_standard(
        payload, facts_verified=False, note="the render left facts out", handle="hb-aaaaaaaaaaaa",
        standard="declared-class-with-count")
    assert adjusted is None and reason == "cannot_state_the_omission_count" and stated is None


def test_the_standard_function_never_verifies_for_itself():
    """It takes the verdict; it must not re-derive one, or a caller's own verifier stops being authoritative."""
    source = (ROOT / "src" / "hookbrake" / "controller.py").read_text(encoding="utf-8")
    body = source.split("def apply_safety_standard", 1)[1].split("\ndef ", 1)[0]
    assert "invariants.verify" not in body
