"""Three evidence levels, so a decision states what it knows rather than assuming one tokenizer speaks for all.

The correction this module exists for: exact local tokenization establishes exact local *payload* counts. It does not
establish session profitability, and its absence does not make optimisation impossible. So there are three levels,
and each one admits a different class of transformation:

1. `exact-local`: a verified model-to-tokenizer mapping. A candidate can be admitted on measured token counts.
2. `calibrated-policy`: a provider-specific policy measured for that provider. A candidate can be admitted when the
   policy's measured worst case is still positive.
3. `conservative-native-fallback`: no evidence. Only transformations that cannot change the token sequence are
   admitted (whitespace and formatting that the tokenizer provably ignores is not assumed: a fallback admits nothing
   that removes content), and every decision says what would raise the level.

Claude and Gemini are supported targets at levels 2 and 3. Their counts are never fabricated and OpenAI's encoding is
never used as evidence about them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

EXACT_LOCAL = "exact-local"
CALIBRATED_POLICY = "calibrated-policy"
CONSERVATIVE_FALLBACK = "conservative-native-fallback"

LEVELS: Tuple[str, ...] = (EXACT_LOCAL, CALIBRATED_POLICY, CONSERVATIVE_FALLBACK)


@dataclass(frozen=True)
class Policy:
    """A provider-specific optimisation policy, measured on that provider.

    `worst_case_tokens_per_candidate` is the smallest measured token change across the calibration set, signed: a
    policy may only admit a candidate whose predicted saving exceeds the magnitude of its own worst case.
    `measured_with` names exactly what produced the numbers, so a reader can tell a provider measurement from an
    estimate borrowed from someone else's tokenizer.
    """

    provider: str
    models: Tuple[str, ...]
    worst_case_tokens_per_candidate: int
    measured_with: str
    samples: int
    notes: str = ""


# Measured policies, keyed by provider family. Empty on purpose: no provider measurement exists for Claude or Gemini
# in this repository, and inventing one would be exactly the borrowing this module forbids. A policy lands here only
# with `measured_with` naming a real measurement and `samples` naming how many.
POLICIES: Dict[str, Policy] = {}


def policy_for(model: str) -> Optional[Policy]:
    from .tokenizers import family_for

    family, _known = family_for(model)
    return POLICIES.get(family)


def level_for(model: str) -> Tuple[str, str]:
    """The evidence level for a model and the reason for it. Never raises, never guesses a count."""
    from .tokenizers import provider_for

    provider = provider_for(model)
    if provider.available and provider.exact and provider.counter is not None:
        return EXACT_LOCAL, f"exact local counter available ({provider.reason})"
    policy = policy_for(model)
    if policy is not None:
        return CALIBRATED_POLICY, (f"{policy.provider} policy measured on {policy.samples} samples with "
                                   f"{policy.measured_with}")
    if provider.family == "unknown":
        return CONSERVATIVE_FALLBACK, "no tokenizer mapping and no measured policy for this model"
    return CONSERVATIVE_FALLBACK, (f"{provider.family} is a supported target but no provider measurement exists here "
                                   f"({provider.reason}); what would raise this level is a measured policy for "
                                   f"{provider.family} recorded with its sample count and the tool that produced it")


@dataclass
class Admission:
    """Whether a candidate may be admitted at this level, and what that rests on."""

    admitted: bool
    level: str
    reason: str
    predicted_tokens: Optional[int] = None
    threshold: Optional[int] = None


def admit(model: str, *, content_removed: bool, exact_saving: Optional[int] = None,
          policy_saving: Optional[int] = None) -> Admission:
    """Decide admission at the model's evidence level.

    `content_removed` says whether the transformation deletes content (as opposed to re-rendering the same content).
    A fallback admits nothing that removes content, because it has no measurement saying what that costs in tokens.
    """
    level, why = level_for(model)
    if level == EXACT_LOCAL:
        if exact_saving is None:
            return Admission(False, level, f"{why}; no exact saving was measured for this candidate")
        return Admission(exact_saving > 0, level, why, predicted_tokens=exact_saving, threshold=0)
    if level == CALIBRATED_POLICY:
        policy = policy_for(model)
        assert policy is not None
        if policy_saving is None:
            return Admission(False, level, f"{why}; no policy-estimated saving for this candidate")
        threshold = abs(policy.worst_case_tokens_per_candidate)
        return Admission(policy_saving > threshold, level, why, predicted_tokens=policy_saving, threshold=threshold)
    if content_removed:
        return Admission(False, level, f"{why}; a fallback admits no transformation that removes content")
    return Admission(True, level, f"{why}; the transformation preserves content", threshold=0)


def describe_levels() -> str:
    """One line per level for a report or a `doctor` row."""
    return "\n".join([
        f"{EXACT_LOCAL}: verified model-to-tokenizer mapping; candidates admitted on measured token counts",
        f"{CALIBRATED_POLICY}: provider-specific policy with a measured worst case; nothing admitted above it",
        f"{CONSERVATIVE_FALLBACK}: no evidence; only content-preserving transformations are admitted",
    ])
