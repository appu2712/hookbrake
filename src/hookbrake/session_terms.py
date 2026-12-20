"""Empirical terms for the net-benefit controller, measured from session records.

The controller's `extra_model_calls`, `extra_tool_calls` and recovery terms cannot be seen in advance by the wrapper.
The honest way to give them a value is to measure them from the user's own sessions, and to say how many sessions
that value came from:

* **P(retrieval)**: of the sessions where a compaction pointer was emitted, what fraction had a subsequent artifact
  retrieval, and what that retrieval cost.
* **extra_tool_calls**: the retrieval calls themselves, which are the tool calls a compaction caused.
* **extra_model_calls**: the turns between the pointer and the next substantive action, which in practice is the
  number of retrievals, each of which is a turn.

Every value carries its sample size and is marked `empirical`, never `bound`. Below the minimum sample the value is
`UNKNOWN` and the controller stays in shadow. That is the correct outcome, not a failure: a term invented from three
sessions would be the fitted curve in a new costume.

This module deliberately takes plain observations rather than reading the database itself, so the estimator can be
tested without a session history and so the caller decides where the records come from.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

from .netbenefit import UNKNOWN

# A small sample is reported as a WIDE interval rather than as silence: a tool at this stage will not accumulate
# hundreds of pointer sessions quickly, and a wide empirical interval from a handful is more useful than nothing.
# Below MIN_SESSIONS there is no interval worth reporting and every term is unknown.
MIN_SESSIONS = 3
NARROW_SAMPLE = 20  # below this the interval is labelled empirical-wide


@dataclass(frozen=True)
class SessionObservation:
    """What one session contributed to the measurement."""

    session_id: str
    pointer_emitted: bool
    retrieval_calls: int = 0
    retrieval_chars: int = 0
    turns_after_pointer: int = 0


@dataclass(frozen=True)
class EmpiricalTerm:
    name: str
    value: object                 # float/int, or UNKNOWN
    sample_size: int
    method: str                   # "empirical" | "empirical-wide" | "unknown"
    note: str = ""
    lower: object = UNKNOWN       # interval bounds where a proportion is reported
    upper: object = UNKNOWN

    @property
    def known(self) -> bool:
        return self.value is not UNKNOWN


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / float(denominator) if denominator else 0.0


def _wilson(successes: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """95% Wilson interval for a proportion. Honest at small n: it stays wide rather than pretending a 4-of-10
    sample pins the rate."""
    if n == 0:
        return 0.0, 1.0
    p = successes / float(n)
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def estimate(observations: Iterable[SessionObservation], *, min_sessions: int = MIN_SESSIONS) -> List[EmpiricalTerm]:
    """Measure the three terms, or return UNKNOWN for each when there is not enough evidence."""
    obs = list(observations)
    with_pointer = [o for o in obs if o.pointer_emitted]
    n = len(with_pointer)
    if n < min_sessions:
        note = f"{n} sessions with a pointer; at least {min_sessions} are needed before even a wide interval is claimed"
        return [
            EmpiricalTerm("retrieval_probability", UNKNOWN, n, "unknown", note),
            EmpiricalTerm("retrieval_tokens", UNKNOWN, n, "unknown", note),
            EmpiricalTerm("extra_tool_calls", UNKNOWN, n, "unknown", note),
            EmpiricalTerm("extra_model_calls", UNKNOWN, n, "unknown", note),
        ]

    retrieved = [o for o in with_pointer if o.retrieval_calls > 0]
    probability = _ratio(len(retrieved), n)
    low, high = _wilson(len(retrieved), n)
    method = "empirical" if n >= NARROW_SAMPLE else "empirical-wide"
    token_samples = [o.retrieval_chars / 4.0 for o in retrieved if o.retrieval_chars > 0]
    mean_tokens: object = (sum(token_samples) / len(token_samples)) if token_samples else UNKNOWN
    mean_calls = _ratio(sum(o.retrieval_calls for o in with_pointer), n)
    mean_turns = _ratio(sum(o.turns_after_pointer for o in with_pointer), n)
    return [
        EmpiricalTerm("retrieval_probability", round(probability, 4), n, method,
                      "fraction of pointer sessions with a subsequent artifact retrieval; the interval is a 95% "
                      "Wilson interval, not a bound on the true rate",
                      lower=round(low, 4), upper=round(high, 4)),
        EmpiricalTerm("retrieval_tokens",
                      round(mean_tokens, 1) if isinstance(mean_tokens, float) else UNKNOWN,
                      len(token_samples), method if isinstance(mean_tokens, float) else "unknown",
                      "mean retrieval size in tokens at 4 chars/token; a local estimate, not a provider count"),
        EmpiricalTerm("extra_tool_calls", round(mean_calls, 4), n, method,
                      "retrieval calls per pointer session: the tool calls a compaction caused"),
        EmpiricalTerm("extra_model_calls", round(mean_turns, 4), n, method,
                      "turns between the pointer and the next substantive action"),
    ]


def controller_inputs(terms: Iterable[EmpiricalTerm]) -> Tuple[dict, Tuple[str, ...]]:
    """Map the measured terms onto `netbenefit.decide` keyword arguments, with the sample sizes as assumptions."""
    by_name = {t.name: t for t in terms}
    assumptions = tuple(
        f"{t.name} is an empirical estimate from {t.sample_size} sessions, not a bound" for t in terms if t.known
    )
    unknown = tuple(t.name for t in terms if not t.known)
    kwargs = {
        "extra_tool_calls": by_name["extra_tool_calls"].value,
        "extra_model_calls": by_name["extra_model_calls"].value,
        # Polling is a repeat pattern the breaker already counts; until it is measured per session it stays unknown.
        "polling": UNKNOWN,
    }
    return kwargs, assumptions + unknown


def observations_from_metrics(rows: Iterable[tuple]) -> List[SessionObservation]:
    """Build session observations from recorded metric rows: (session_id, event_type, decision).

    `pointer_emitted` counts every session where a pointer was in play, accepted or rejected, so the denominator
    includes the sessions that went badly. `artifact_retrieval` counts the retrievals themselves.
    """
    per_session: dict = {}
    for row in rows:
        try:
            session_id, event_type, decision = row[0], row[1], row[2]
        except (TypeError, IndexError):
            continue
        entry = per_session.setdefault(str(session_id), {"pointer": False, "calls": 0})
        if event_type == "pointer_emitted":
            entry["pointer"] = True
        elif event_type == "artifact_retrieval":
            entry["calls"] += 1
            entry["pointer"] = True
    return [
        SessionObservation(session_id=sid, pointer_emitted=entry["pointer"],
                           retrieval_calls=entry["calls"], turns_after_pointer=entry["calls"])
        for sid, entry in per_session.items()
    ]
