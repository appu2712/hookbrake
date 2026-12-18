"""P11 controller: shadow mode, decline-first, safety, overhead and fallback.

The dev split is exercised here; the holdout split is deliberately NOT run by this suite, because the preregistration
allows it once (see docs/audit/p11-preregistration.md and docs/audit/p11-result.md).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import pytest  # noqa: E402

from hookbrake import controller as ctl  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402
import p11_eval  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
PYTEST_LOG = (FIXTURES / "noisy_pytest_1fail59pass.txt").read_text(encoding="utf-8")


def test_a_decline_is_a_first_class_outcome_with_a_recorded_reason():
    out = ctl.decide("a short line with nothing to compact")
    assert out.action == "decline"
    assert out.strategy == "native"
    # The label is now specific: nothing was built at all for a one-line payload, which is not the same finding as a
    # candidate that was built, verified and too small. See tests/test_controller_strategy.py for the other two labels.
    assert out.reasons and out.reasons[0] == "no_candidate_applies", out.reasons
    assert out.payload == out.emitted


def test_shadow_mode_emits_the_baseline_byte_for_byte(tmp_path):
    out = ctl.decide(PYTEST_LOG, artifacts_dir=tmp_path)
    assert out.action == "choose", out.reasons
    assert out.payload != PYTEST_LOG, "the controller must have found something to choose"
    assert out.emitted == PYTEST_LOG, "shadow mode changes nothing the model sees"
    assert out.overhead_chars == 0
    assert out.shadow is True and out.mode == "shadow"


def test_a_candidate_that_fails_its_verifier_is_never_chosen(monkeypatch):
    real = ctl._verify

    def fake(payload, original, strategy, handle, artifacts_dir, standard="declared-class", preservation=""):
        if strategy == "native":
            return real(payload, original, strategy, handle, artifacts_dir, standard, preservation)
        return {"verified": False, "route": "none", "note": "forced failure"}

    monkeypatch.setattr(ctl, "_verify", fake)
    out = ctl.decide(PYTEST_LOG)
    assert out.action == "decline"
    assert any(r["why"].startswith("unsafe:") for r in out.rejected), out.rejected


def test_the_gain_floor_blocks_a_marginal_saving():
    out = ctl.decide(PYTEST_LOG, min_save_chars=100_000)
    assert out.action == "decline"
    assert any(r["why"] == "below_gain_floor" for r in out.rejected)


def test_an_unknown_caller_fact_declines_rather_than_guessing():
    out = ctl.decide(PYTEST_LOG, ctx=ctl.Context(safety_decisions_preserved=None))
    assert out.action == "decline"
    assert any("safety_decisions_preserved:unknown" in r["why"] for r in out.rejected)


def test_an_internal_fault_falls_back_to_native(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("injected")

    monkeypatch.setattr(ctl, "compact_output", boom)
    out = ctl.decide(PYTEST_LOG)
    assert out.action == "decline"
    assert out.reasons[0].startswith("controller_exception:")
    assert out.payload == PYTEST_LOG and out.emitted == PYTEST_LOG


def test_the_kill_switch_is_off_by_default_and_is_the_controller_enabled_key():
    """`controller_enabled` is the switch; the dataclass default keeps the controller off."""
    assert HookBrakeConfig().controller_enabled is False
    off = ctl.decide_with_config(PYTEST_LOG, HookBrakeConfig())
    assert off.action == "decline" and off.reasons == ["controller_disabled_in_config"]
    assert off.payload == PYTEST_LOG
    on = ctl.decide_with_config(PYTEST_LOG, HookBrakeConfig(controller_enabled=True))
    assert on.action == "choose"


def test_the_same_input_gives_the_same_decision(tmp_path):
    a = ctl.decide(PYTEST_LOG, artifacts_dir=tmp_path)
    b = ctl.decide(PYTEST_LOG, artifacts_dir=tmp_path)
    assert (a.action, a.strategy) == (b.action, b.strategy)


def test_an_exact_tie_goes_to_the_simpler_mechanism(monkeypatch):
    payload = "x" * 100
    real = ctl._build

    def fake(name, text, artifacts_dir, threshold_chars, shapes=False):
        if name == "native":
            return real(name, text, artifacts_dir, threshold_chars, shapes)
        return payload, None, "diagnostic-facts"

    monkeypatch.setattr(ctl, "_build", fake)
    monkeypatch.setattr(ctl, "_verify", lambda *a, **k: {"verified": True, "route": "diagnostic-facts",
                                                        "note": "forced", "facts_verified": True})
    out = ctl.decide("y" * 4000, min_save_chars=0)
    assert out.action == "choose" and out.strategy == "compactor", "rank 1 must win a tie against rank 2"


def test_the_controller_adds_no_call_of_any_kind():
    """By construction: the module imports no subprocess, socket, urllib, requests or model client."""
    source = (ROOT / "src" / "hookbrake" / "controller.py").read_text(encoding="utf-8")
    for forbidden in ("import subprocess", "import socket", "import urllib", "import requests", "openai", "anthropic"):
        assert forbidden not in source, f"the controller must not reach out: found {forbidden}"


def test_the_preregistration_fixes_the_endpoint_and_the_split():
    doc = (ROOT / "docs" / "audit" / "p11-preregistration.md").read_text(encoding="utf-8")
    for needle in ("noisy_pytest_1fail59pass.txt", "noisy_pytest_40fail.txt", "long_traceback.txt",
                   "build_gcc_errors.txt", "build_gcc_interleaved_canary.txt",
                   "margin 0", "Noninferiority rule", "decline"):
        assert needle in doc, f"the preregistration must name {needle}"


def test_the_dev_split_is_noninferior_and_safe():
    """The preregistered rule, applied to the dev split only."""
    result = p11_eval.evaluate(p11_eval.DEV, standard=ctl.DEFAULT_SAFETY_STANDARD)
    summary = result["summary"]
    assert summary["total_noninferior"], summary
    assert summary["per_fixture_noninferior"], summary["per_fixture"]
    assert summary["unsafe_controller"] == 0
    assert summary["overhead_chars_total"] == 0
    assert summary["emitted_equals_native_everywhere"]


def test_the_eval_reports_a_failing_candidate_rather_than_dropping_it():
    result = p11_eval.evaluate(p11_eval.DEV, standard=ctl.DEFAULT_SAFETY_STANDARD)
    rows = {r["fixture"]: r for r in result["rows"]}
    unverified = [(f, s) for f, r in rows.items() for s, e in r["simple"].items() if e and not e["verified"]]
    assert unverified, "the dev split must show at least one candidate that failed its verifier, or the check is inert"


def test_the_two_safety_standards_disagree_only_where_facts_were_dropped(tmp_path):
    """The declared-class standard admits an artifact-route candidate that dropped facts; the stricter one does not.

    This is the interpretation the preregistration fixed ("fails the independent verifier for its preservation
    class"), pinned here so it cannot drift silently. It is also the decision the P11 holdout exposed as
    load-bearing: on build logs the compactor drops 139 warnings and is admitted only by the artifact route.
    """
    text = (FIXTURES / "build_gcc_errors.txt").read_text(encoding="utf-8")
    loose = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class")
    strict = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="facts-preserved")
    assert loose.action == "choose" and loose.strategy == "compactor", loose.rejected
    row = next(r for r in loose.candidates if r["strategy"] == "compactor")
    assert row["facts_verified"] is False, "this fixture must be the one that drops facts, or the test is inert"
    assert strict.strategy != "compactor", "the stricter standard must reject the artifact-only route here"


# -- the third standard, candidate only --------------------------------------------------------------------------
def test_the_settled_standard_is_the_default(tmp_path):
    """Settled by the user on 15 Dec 2026; the amendment in the cohort-2 preregistration records it."""
    assert ctl.DEFAULT_SAFETY_STANDARD == "declared-class-with-count"
    assert ctl.SAFETY_STANDARDS[0] == "declared-class", "the loose standard stays available, but is not the default"
    text = (FIXTURES / "build_gcc_errors.txt").read_text(encoding="utf-8")
    out = ctl.decide(text, artifacts_dir=tmp_path)
    assert out.stated_count == 139, "the default must state the omission"
    loose = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class")
    assert loose.stated_count is None and "left out of this view" not in loose.payload


def test_declared_class_with_count_states_the_omission_and_the_route(tmp_path):
    text = (FIXTURES / "build_gcc_errors.txt").read_text(encoding="utf-8")
    silent = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class")
    stated = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert stated.action == "choose" and stated.strategy == "compactor"
    assert stated.stated_count == 139, stated.reasons
    assert "139 diagnostic facts left out of this view" in stated.payload
    assert "recoverable" in stated.payload
    assert stated.chosen_chars > silent.chosen_chars, "a stated omission costs characters; that cost is counted"
    assert stated.emitted == text, "still shadow: nothing different is emitted"


def test_declared_class_with_count_leaves_a_clean_candidate_alone(tmp_path):
    out = ctl.decide(PYTEST_LOG, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert out.action == "choose" and out.stated_count is None
    assert "left out of this view" not in out.payload


def test_declared_class_with_count_declines_when_it_cannot_read_the_count(monkeypatch, tmp_path):
    text = (FIXTURES / "build_gcc_errors.txt").read_text(encoding="utf-8")
    real = ctl._verify

    def no_count(payload, original, strategy, handle, artifacts_dir, standard="declared-class", preservation=""):
        row = real(payload, original, strategy, handle, artifacts_dir, standard, preservation)
        if strategy != "native" and row.get("facts_verified") is False:
            row = {**row, "note": "the render left facts out"}   # no count to read
        return row

    monkeypatch.setattr(ctl, "_verify", no_count)
    out = ctl.decide(text, artifacts_dir=tmp_path, safety_standard="declared-class-with-count")
    assert out.action == "decline" and out.reasons[0] == "cannot_state_the_omission_count"
    assert out.emitted == text


# -- the fresh cohort: prepared and preregistered, deliberately not run ------------------------------------------
def test_the_holdout2_cohort_regenerates_byte_for_byte():
    import make_holdout_cohort as gen

    for name, fn in gen.FILES.items():
        on_disk = (gen.OUT / name).read_text(encoding="utf-8")
        assert on_disk == fn(), f"{name} does not regenerate identically; the cohort would drift"


def test_the_holdout2_cohort_is_wired_once_and_named_in_the_evaluation():
    """Wired only after the standard was settled; the once-only rule is in the preregistration and the result doc."""
    source = (ROOT / "tools" / "p11_eval.py").read_text(encoding="utf-8")
    assert "COHORT2" in source
    for name in ("json_github_issues.json", "json_npm_audit.json", "table_ps_aux.txt", "table_kubectl_pods.txt"):
        assert name in source, "the fresh cohort must be named in the evaluation"
    assert not any("holdout2" in x for x in p11_eval.DEV + p11_eval.HOLDOUT), \
        "the fresh cohort must not be mixed into a split that has already been run"


def test_the_holdout2_preregistration_names_the_cohort_and_the_open_parameter():
    doc = (ROOT / "docs" / "audit" / "p11-holdout2-preregistration.md").read_text(encoding="utf-8")
    for needle in ("json_github_issues.json", "json_npm_audit.json", "table_ps_aux.txt", "table_kubectl_pods.txt",
                   "NOT YET RUN", "declared-class-with-count", "run once"):
        assert needle in doc, f"the fresh preregistration must name {needle}"
