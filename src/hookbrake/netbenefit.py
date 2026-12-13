"""Uncertainty-aware net-benefit controller (spec section 1).

The controller answers one question about a candidate payload: is the conservative lower bound on what it saves
worth more than the upper bound on what it costs to live with? It replaces a fitted cost-ratio curve whose outputs
included "a saving of zero, therefore accept" (audit finding A2).

Three terms carry a value today, because they are the ones that can change the sign:

* **Exposures (K).** How many times the emitted payload is re-read before the run ends. Default 1, and recorded as
  an assumption rather than a measurement until per-session usage data exists.
* **Recovery cost.** ``P(retrieval) * tokens(retrieval) + P(rerun) * tokens(rerun)``, charged as an upper bound. A
  pointer that saves 400 tokens and costs a 2,000-token retrieval 30% of the time is a loss, and that is the case
  the shipped gate gets most wrong.
* **Estimation uncertainty.** The lower bound on the character-to-token conversion. Without calibration the wide
  bound is used, not a point estimate: the CJK measurement in the review (an estimate of 500 tokens against a real
  count of roughly 2,000-3,000) is the evidence that a point estimate is not a bound.

The other terms in the spec's list are named and take ``UNKNOWN``. ``UNKNOWN`` never becomes zero: an unknown term
that could move the decision makes the controller reject with the term named, because a controller that refuses
because it cannot bound something is correct, while one that assumes zero is the defect being replaced.

Nothing here spends model quota: every input is arithmetic over the payload about to be emitted.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Tuple


class _Unknown:
    """Sentinel for a term with no calibrated value. Deliberately not falsy: it must not be treated as zero."""

    _instance: Optional["_Unknown"] = None

    def __new__(cls) -> "_Unknown":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "UNKNOWN"

    def __bool__(self) -> None:  # pragma: no cover - guards misuse rather than a path
        raise TypeError("UNKNOWN has no truth value; compare it with `is UNKNOWN`")


UNKNOWN = _Unknown()

# Every term the spec names, in one place so the register and the tests can iterate over them.
TERMS: Tuple[str, ...] = (
    "original_tokens",
    "optimized_tokens",
    "metadata_overhead_tokens",
    "exposures",
    "fresh_cached_split",
    "recovery_cost",
    "extra_model_calls",
    "extra_tool_calls",
    "polling",
    "rerun_cost",
    "information_loss",
    "estimation_uncertainty",
    "host_capability",
)

# Terms whose value is supplied today. Everything else must arrive as a number before a decision is trusted.
_VALUE_BEARING = {"original_tokens", "optimized_tokens", "metadata_overhead_tokens", "exposures",
                  "recovery_cost", "estimation_uncertainty"}

# An unknown value in any of these can change the sign of the decision, so it forces a rejection.
_SIGN_BEARING_UNKNOWNS = ("fresh_cached_split", "extra_model_calls", "extra_tool_calls", "polling",
                          "information_loss", "host_capability", "calibration")


@dataclass(frozen=True)
class Recovery:
    """What it costs when the model has to go and look at what was replaced.

    All four values must be known for the cost to be bounded. A candidate that cannot be retrieved at all (no
    artifact pointer, nothing removed) passes 0.0 for both probabilities, which is a measurement, not a guess.
    """

    retrieval_probability: object = UNKNOWN
    retrieval_tokens: object = UNKNOWN
    rerun_probability: object = UNKNOWN
    rerun_tokens: object = UNKNOWN

    def bound(self) -> Tuple[Optional[float], str]:
        """(upper bound on recovery tokens, reason it could not be computed)."""
        for name, value in (("retrieval_probability", self.retrieval_probability),
                            ("retrieval_tokens", self.retrieval_tokens),
                            ("rerun_probability", self.rerun_probability),
                            ("rerun_tokens", self.rerun_tokens)):
            if value is UNKNOWN:
                return None, f"{name} is unknown"
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None, f"{name} is not a number ({value!r})"
            try:
                finite = math.isfinite(value)
            except (OverflowError, TypeError):
                # An integer too large for a float is finite as an integer but cannot join float arithmetic safely.
                return None, f"{name} is outside the supported numeric range ({value!r})"
            if not finite:
                return None, f"{name} is nonfinite"
            if value < 0:
                return None, f"{name} is negative ({value!r})"
        for name, value in (("retrieval_probability", self.retrieval_probability),
                            ("rerun_probability", self.rerun_probability)):
            if value > 1:
                return None, f"{name} is not a probability ({value!r})"
        return (float(self.retrieval_probability) * float(self.retrieval_tokens)
                + float(self.rerun_probability) * float(self.rerun_tokens)), ""


@dataclass(frozen=True)
class Decision:
    admitted: bool
    reason: str
    benefit_lower_tokens: Optional[float]
    cost_upper_tokens: Optional[float]
    margin_tokens: Optional[float]
    terms: Dict[str, object]
    assumptions: Tuple[str, ...] = ()


def _finite(value: object) -> bool:
    """True for a finite int or float. An int too large for a float is not usable in this arithmetic."""
    try:
        return math.isfinite(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError):
        return False


def _reject(reason: str, terms: Dict[str, object], assumptions: Tuple[str, ...] = (),
            cost_upper: Optional[float] = None, benefit_lower: Optional[float] = None) -> Decision:
    margin = None if (cost_upper is None or benefit_lower is None) else benefit_lower - cost_upper
    return Decision(False, reason, benefit_lower, cost_upper, margin, terms, assumptions)


def decide(
    *,
    original_tokens: int,
    optimized_tokens: int,
    recovery: Recovery = Recovery(),
    exposures: int = 1,
    exposures_measured: bool = False,
    metadata_overhead_tokens: int = 0,
    safety_margin_tokens: float = 0.0,
    estimation_uncertainty: object = UNKNOWN,
    information_loss: object = UNKNOWN,
    extra_model_calls: object = UNKNOWN,
    extra_tool_calls: object = UNKNOWN,
    polling: object = UNKNOWN,
    fresh_cached_split: object = UNKNOWN,
    host_capability: object = UNKNOWN,
    calibration: object = UNKNOWN,
) -> Decision:
    """Decide whether a candidate payload is worth emitting.

    Admitted only when the conservative lower bound on benefit clears the upper bound on cost by the safety
    margin. Any term that could change the sign and has no value forces a rejection that names it.
    """
    terms: Dict[str, object] = {
        "original_tokens": original_tokens,
        "optimized_tokens": optimized_tokens,
        "metadata_overhead_tokens": metadata_overhead_tokens,
        "exposures": exposures,
        "fresh_cached_split": fresh_cached_split,
        "recovery_cost": UNKNOWN,
        "extra_model_calls": extra_model_calls,
        "extra_tool_calls": extra_tool_calls,
        "polling": polling,
        "rerun_cost": UNKNOWN,
        "information_loss": information_loss,
        "estimation_uncertainty": estimation_uncertainty,
        "host_capability": host_capability,
        "calibration": calibration,
    }
    assumptions = [] if exposures_measured else ["exposures K=%d is an assumption, not a measurement" % exposures]

    for name in ("original_tokens", "optimized_tokens", "metadata_overhead_tokens", "exposures"):
        value = terms[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return _reject(f"invalid input: {name} is not a non-negative integer ({value!r})", terms,
                           tuple(assumptions))
    if exposures < 1:
        return _reject("invalid input: exposures must be at least 1; an emitted payload is read at least once",
                       terms, tuple(assumptions))
    # The safety margin guards against marginal decisions, so a negative one defeats its purpose and a nonfinite
    # one makes the arithmetic meaningless. `float("nan") < 0` is False, which is why the comparison alone is not
    # enough.
    if (isinstance(safety_margin_tokens, bool) or not isinstance(safety_margin_tokens, (int, float))
            or not _finite(safety_margin_tokens) or safety_margin_tokens < 0):
        return _reject(f"invalid safety margin ({safety_margin_tokens!r})", terms, tuple(assumptions))

    saved = original_tokens - optimized_tokens - metadata_overhead_tokens
    if saved <= 0:
        return _reject(f"the candidate does not save tokens (saved {saved})", terms, tuple(assumptions))

    # Recovery: bounded, or the decision is not trusted.
    recovery_tokens, why = recovery.bound()
    if recovery_tokens is None:
        return _reject(f"recovery cost cannot be bounded: {why}", terms, tuple(assumptions))
    terms["recovery_cost"] = recovery_tokens
    terms["rerun_cost"] = float(recovery.rerun_probability) * float(recovery.rerun_tokens)

    # Information loss is a risk, not a cost: any is a rejection until it can be bounded.
    if information_loss is True:
        return _reject("information loss: the candidate drops content with no bounded retrieval path", terms,
                       tuple(assumptions))
    if information_loss is not False:
        return _reject("information loss is unknown: the candidate's completeness cannot be bounded", terms,
                       tuple(assumptions))

    if isinstance(estimation_uncertainty, bool) or not isinstance(estimation_uncertainty, (int, float)):
        return _reject("estimation uncertainty is unknown: the token conversion has no bound", terms,
                       tuple(assumptions))
    if not 0.0 < float(estimation_uncertainty) <= 1.0:
        return _reject(f"invalid input: estimation uncertainty must be in (0, 1] ({estimation_uncertainty!r})",
                       terms, tuple(assumptions))
    if calibration is UNKNOWN:
        return _reject("token calibration is unknown: the wide bound cannot be narrowed", terms,
                       tuple(assumptions))

    unknown_sign_terms = [n for n in _SIGN_BEARING_UNKNOWNS
                          if n in terms and terms[n] is UNKNOWN]
    if unknown_sign_terms:
        return _reject("cannot bound: " + ", ".join(sorted(unknown_sign_terms)) + " (unknown is not zero)",
                       terms, tuple(assumptions))

    for name in ("extra_model_calls", "extra_tool_calls", "polling"):
        value = terms[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not _finite(value) or value < 0:
            return _reject(f"invalid input: {name} is not a finite non-negative number ({value!r})", terms,
                           tuple(assumptions))

    # Conservative lower bound on benefit: one exposure, the wide token bound, no credit for later re-reads.
    benefit_lower = float(saved) * float(estimation_uncertainty)
    cost_upper = recovery_tokens + float(extra_model_calls) + float(extra_tool_calls) + float(polling)
    cost_upper += float(safety_margin_tokens)
    margin = benefit_lower - cost_upper
    if not (_finite(benefit_lower) and _finite(cost_upper) and _finite(margin)):
        # Derived arithmetic can overflow even when every input was finite, so the result is checked too.
        return _reject("the derived arithmetic is not finite, so no decision can be trusted", terms,
                       tuple(assumptions))
    if margin <= 0:
        return _reject(
            f"the conservative bound does not clear the cost: benefit >= {benefit_lower:.0f} tokens against "
            f"cost <= {cost_upper:.0f} tokens", terms, tuple(assumptions),
            cost_upper=cost_upper, benefit_lower=benefit_lower)
    return Decision(True,
                    f"benefit >= {benefit_lower:.0f} tokens clears cost <= {cost_upper:.0f} tokens "
                    f"by {margin:.0f}", benefit_lower, cost_upper, margin, terms, tuple(assumptions))
