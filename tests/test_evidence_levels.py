"""Sixth directive: the three evidence levels, and the two rules that keep them honest.

Claude and Gemini must remain supported targets; their token counts must never be fabricated and OpenAI measurements
must never be presented as evidence about them.
"""

from __future__ import annotations

from hookbrake import evidence


def test_an_exact_model_is_level_one_and_admits_on_measured_tokens():
    level, why = evidence.level_for("gpt-4o")
    if level != evidence.EXACT_LOCAL:
        import pytest
        pytest.skip("no local o200k encoding in this environment")
    assert "exact local counter" in why
    admitted = evidence.admit("gpt-4o", content_removed=True, exact_saving=12)
    assert admitted.admitted and admitted.level == evidence.EXACT_LOCAL
    declined = evidence.admit("gpt-4o", content_removed=True, exact_saving=0)
    assert not declined.admitted


def test_claude_and_gemini_are_supported_targets_not_unsupported_models():
    for model in ("claude-sonnet-4", "gemini-2.5-pro"):
        level, why = evidence.level_for(model)
        assert level in evidence.LEVELS
        assert "supported target" in why or "measured policy" in why, why
        assert "unsupported" not in why


def test_no_provider_measurement_is_invented():
    """The policy table is empty because no provider measurement exists here, and that is the honest state."""
    assert evidence.POLICIES == {}
    assert evidence.policy_for("claude-sonnet-4") is None


def test_a_fallback_refuses_any_transformation_that_removes_content():
    decision = evidence.admit("claude-sonnet-4", content_removed=True)
    assert not decision.admitted
    assert decision.level == evidence.CONSERVATIVE_FALLBACK
    assert "removes content" in decision.reason


def test_a_fallback_admits_a_content_preserving_transformation():
    decision = evidence.admit("claude-sonnet-4", content_removed=False)
    assert decision.admitted
    assert "preserves content" in decision.reason


def test_an_unknown_model_gets_the_fallback_with_a_reason():
    level, why = evidence.level_for("some-unmapped-model")
    assert level == evidence.CONSERVATIVE_FALLBACK
    assert "no tokenizer mapping" in why


def test_a_measured_policy_would_be_used_and_its_worst_case_is_the_threshold(monkeypatch):
    policy = evidence.Policy(provider="claude-local", models=("claude-sonnet-4",),
                             worst_case_tokens_per_candidate=-6, measured_with="a provider token report",
                             samples=120)
    monkeypatch.setitem(evidence.POLICIES, "claude-local", policy)
    level, why = evidence.level_for("claude-sonnet-4")
    assert level == evidence.CALIBRATED_POLICY
    assert "120 samples" in why
    admitted = evidence.admit("claude-sonnet-4", content_removed=True, policy_saving=10)
    assert admitted.admitted and admitted.threshold == 6
    refused = evidence.admit("claude-sonnet-4", content_removed=True, policy_saving=4)
    assert not refused.admitted, "a saving inside the policy's worst case is not evidence"


def test_the_levels_are_described_without_claiming_more_than_they_are():
    text = evidence.describe_levels()
    assert evidence.EXACT_LOCAL in text and evidence.CALIBRATED_POLICY in text and evidence.CONSERVATIVE_FALLBACK in text
    # This line used to end in `or True`, which asserts nothing at all. The claim under test is that no level's
    # description suggests the payload itself was inspected, and that every level carries a description.
    assert "payload" not in text.lower(), "a level description claims payload content was inspected"
    for name in (evidence.EXACT_LOCAL, evidence.CALIBRATED_POLICY, evidence.CONSERVATIVE_FALLBACK):
        line = next((l for l in text.splitlines() if l.startswith(name + ":")), "")
        assert line.split(":", 1)[1].strip(), f"{name} is described with nothing after the colon"
