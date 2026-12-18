"""Per-output profit gate: is compacting this output predicted to save, or only to hide?

The counted runs give a model of what a digest saves on a run. From the 591-run cost model (30 same-batch
comparisons, 28 Codex pairs, 10 Dec 2026):

    X = ((S - s) / 4) * (N_after + 1) / T
    token ratio = 0.978 * e ** (-0.64 * X)

where S is the largest tool output in characters, s is what the compactor leaves of it, N_after is the number of
tool calls after that output appears, T is the run's total tokens, and 4 characters is one token. The cost ratio
follows the leverage measured in the same data: multiply the token change by about 1.6 when it is a compaction
saving (about 0.4 when it is a call-count loss).

Everything here is arithmetic on the output about to be compacted, so it costs no model quota. The gate answers
one question: does this output's predicted cost ratio clear the bar for "a real saving"? If not, the output is
left untouched, because a digest that saves little still costs the agent a turn to go and look.

The model is honest about its limits: leave-one-task-out mean absolute error 0.088, worst 0.356, and its two
largest misses were both cases where the digest changed what the agent did next, which nothing here can predict.
So the gate is a floor on expected value, not a promise about any single run.

PROVENANCE, and why nothing may lean on this curve (sixth directive, section 5.2). Two versions of the fit have
been reported: 0.978 * exp(-0.64 X), which is what the constants below implement, and 0.975 * exp(-0.70 X), which
appears in an earlier report. The training rows are not in the repository, so neither can be reproduced, and the
difference between them cannot be resolved by inspection. Per the directive the curve is therefore recorded as
UNSUPPORTED rather than re-fitted or preferred, `profit_gate` stays off by default (the size threshold decides),
and no admission, benchmark or README number may cite it as evidence. Re-fitting requires the counted rows; until
they exist, this module is arithmetic on an unverified curve and says so.
"""
import math
from dataclasses import dataclass

# List rates used in every counted batch, dollars per million tokens (Codex).
FRESH_INPUT_USD_PER_M = 2.00
CACHED_INPUT_USD_PER_M = 0.10
OUTPUT_USD_PER_M = 10.00

# The fit's provenance: the counted rows that produced it are not in the repository, and a second reported variant
# (0.975 * exp(-0.70 X)) cannot be reconciled with this one. Recorded, not hidden (see the module docstring).
FIT_PROVENANCE = "unsupported: training rows absent, two reported variants unreconciled"

from .units import CHARS_PER_TOKEN  # one definition, in units.py
# Fit on the 28 Codex comparisons.
TOKEN_RATIO_CEILING = 0.978
TOKEN_RATIO_DECAY = 0.64
# Measured leverage: a compaction saving moves cost about 1.6x the token change.
COMPACTION_COST_LEVERAGE = 1.6


def x_factor(chars_before: int, chars_after: int, calls_after: int, run_tokens: int) -> float:
    """X, the modelled share of the run the saved characters would have been re-billed in."""
    if run_tokens <= 0:
        return 0.0
    saved_tokens = (chars_before - chars_after) / CHARS_PER_TOKEN
    return saved_tokens * (calls_after + 1) / float(run_tokens)


def predict_token_ratio(x: float) -> float:
    """Predicted token ratio for a compaction (1.0 = no change)."""
    return TOKEN_RATIO_CEILING * math.exp(-TOKEN_RATIO_DECAY * max(0.0, x))


def predict_cost_ratio(token_ratio: float) -> float:
    """Predicted cost ratio. A token saving on compaction is worth more than its token share, because the
    tokens it removes are the ones re-read fresh on every later call."""
    return 1.0 - (1.0 - token_ratio) * COMPACTION_COST_LEVERAGE


@dataclass(frozen=True)
class GateDecision:
    compact: bool
    x: float
    token_ratio: float
    cost_ratio: float
    reason: str


def _invalid(chars_before: int, chars_after: int, calls_after: int, run_tokens: int, bar: int) -> str:
    """Name the first invalid input, or '' when every value is usable."""
    for name, value in (("chars_before", chars_before), ("chars_after", chars_after),
                        ("calls_after", calls_after), ("run_tokens", run_tokens)):
        if isinstance(value, bool) or not isinstance(value, int):
            return f"{name} is not an integer ({value!r})"
        if value < 0:
            return f"{name} is negative ({value!r})"
    if run_tokens == 0:
        return "the run size is unknown (run_tokens = 0)"
    if isinstance(bar, bool) or not isinstance(bar, int) or not 0 <= bar <= 100:
        return f"the cost-ratio bar is not a percentage between 0 and 100 ({bar!r})"
    return ""


def gate(chars_before: int, chars_after: int, calls_after: int, run_tokens: int,
         max_cost_ratio_pct: int = 95, *, min_saving_pct: int | None = None) -> GateDecision:
    """Decide whether compacting this output is predicted to be worth it.

    `max_cost_ratio_pct` is the predicted cost ratio a compaction has to come in at or below (95 = at most 0.95,
    a 5% cost saving). The older keyword `min_saving_pct` meant exactly the same thing despite its name and is
    still accepted as an alias (audit finding A4).

    Invalid input, an unknown run size, a candidate that does not shrink, or a predicted saving under one token
    all return "do not compact" with the reason, so a caller never has to guard the call (findings A1-A3). The
    cost ratio is reported signed. The shipped 0.5.x code clamped it at zero, which turned "the model is
    extrapolating past its fit" into "the saving is exactly the whole cost" and let the gate accept it (finding
    A2). A negative ratio is now a domain violation: the candidate is refused with that reason instead of being
    credited.
    """
    if min_saving_pct is not None:  # legacy alias, same meaning
        max_cost_ratio_pct = min_saving_pct
    problem = _invalid(chars_before, chars_after, calls_after, run_tokens, max_cost_ratio_pct)
    if problem:
        return GateDecision(False, 0.0, 1.0, 1.0, f"invalid input: {problem}; the output is left alone")
    if chars_after >= chars_before:
        return GateDecision(False, 0.0, 1.0, 1.0, "compaction would not shrink the output")
    x = x_factor(chars_before, chars_after, calls_after, run_tokens)
    token_ratio = predict_token_ratio(x)
    cost_ratio = predict_cost_ratio(token_ratio)
    saved_tokens = (chars_before - chars_after) / CHARS_PER_TOKEN * (calls_after + 1)
    if saved_tokens < 1.0:
        return GateDecision(False, x, token_ratio, cost_ratio,
                            "the predicted saving is under one token, so there is nothing to save")
    if cost_ratio < 0.0:
        return GateDecision(False, x, token_ratio, cost_ratio,
                            f"predicted cost ratio {cost_ratio:.3f} is outside the fitted model's domain "
                            f"(the fit covers [0, 1]); the model is extrapolating, so this candidate is refused "
                            f"rather than credited")
    threshold = max_cost_ratio_pct / 100.0
    if cost_ratio > threshold:
        return GateDecision(False, x, token_ratio, cost_ratio,
                            f"predicted cost ratio {cost_ratio:.3f} is above {threshold:.2f}: not a real saving")
    return GateDecision(True, x, token_ratio, cost_ratio,
                        f"predicted cost ratio {cost_ratio:.3f} clears {threshold:.2f}")
