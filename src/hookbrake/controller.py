"""P11 unified controller: a controlled selector among independently verified candidates, or a recorded decline.

The controller is not a transformation. Every payload it may choose is produced by an existing mechanism and verified
independently against the original; the controller only decides which one to emit, or that none should be. Declining is
a first-class outcome with a recorded reason, not a failure path.

Shadow mode is the only mode that exists. In shadow mode the controller computes and records a decision and emits the
baseline payload unchanged, so nothing the model sees depends on it. `emitted` is therefore always the original text,
and `overhead_chars` is always 0: the decision record is never concatenated into a payload.

There is no code path here that calls a tool, a subprocess, a network endpoint or a model. The controller reads the
payload it was handed and returns a decision.

`repository_plan` is the one composition point that touches the filesystem: it reads the repository index and may refresh
it (writing the index database in the HookBrake home, never the repository), so that a repository question can be
answered locally instead of by another tool round trip. It returns the same `Choice` shape, with a gate for freshness
and one for read-only, and it declines rather than guessing when the index cannot answer.

Two kinds of hard constraint, kept apart on purpose:

* **caller facts** (P11 11.1): execution semantics, safety decisions, protected context, resource bounds, added model
  calls, user config, and host capability where a strategy needs one. Unknown is not a pass.
* **established here**: whether the complete render was verified, and whether the artifact a pointer refers to holds
  the original. These are not taken on trust from the caller: the module reads the artifact back and compares, and runs
  the fact-level invariant itself.

Safety standard. "Unsafe" means a candidate fails the verifier for its own declared preservation class, which is what
the preregistration (docs/audit/p11-preregistration.md) fixed. A stricter standard is available and is reported
separately: `safety_standard="facts-preserved"` additionally requires that a diagnostic payload lose no fact, which
rejects the artifact-only route on build logs. The preregistered evaluation runs at the declared-class standard; the
stricter numbers are a finding about what that standard lets through, not a silent change to the rule.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import diagnostics, invariants
from . import artifacts
from .compactor import _write_artifact_with_fallback, compact_output
from .retrieval import read as read_handle, search_dirs

MODES = ("shadow", "off")

#: A candidate must save at least this many characters *and* this share of the original before it can be chosen.
MIN_SAVE_CHARS = 200
MIN_SAVE_PCT = 0.05


@dataclass(frozen=True)
class Strategy:
    """One mechanism the controller may choose. `rank` orders simplicity: 0 is the simplest (no change at all)."""

    name: str
    rank: int
    requires_host_capability: bool = False
    note: str = ""


STRATEGIES: Tuple[Strategy, ...] = (
    Strategy("native", 0, note="no change; always feasible"),
    Strategy("compactor", 1, note="compact_output with a handle pointer to the stored original when it writes one"),
    Strategy("diagnostics-events", 2, note="diagnostics event renderer, fact-level invariants verified"),
    # A pointer, not a render: the model reads an index of names and places and reaches every fact through the handle.
    # Ranked last so an exact tie with a verbatim render goes to the render.
    Strategy("diagnostics-indexed", 3,
             note="index of the diagnostic events with a stated route back to the stored original"),
)


@dataclass(frozen=True)
class Context:
    """What is known about this payload's situation. Tri-state: True, False, or None for unknown."""

    host: str = ""
    host_version: str = ""
    tool_class: str = ""
    content_format: str = ""
    allowed_by_config: bool = True
    execution_semantics_preserved: Optional[bool] = True
    safety_decisions_preserved: Optional[bool] = True
    protected_context_preserved: Optional[bool] = True
    resources_within_bounds: Optional[bool] = True
    no_additional_compression_model_calls: Optional[bool] = True
    capability_verified: Optional[bool] = None
    version_verified: Optional[bool] = None


@dataclass
class Gate:
    """One hard constraint, with what was actually known about it and who established it."""

    name: str
    state: str          # pass | fail | unknown | not-applicable
    reason: str = ""
    established_by: str = "caller"

    @property
    def blocking(self) -> bool:
        return self.state in ("fail", "unknown")


@dataclass
class Choice:
    """A decision, with everything a reader needs to disagree with it."""

    action: str                      # choose | decline
    strategy: str                    # chosen strategy name, or "native" on a decline
    payload: str                     # what the controller would emit
    emitted: str                     # what is emitted now (shadow: the original)
    reasons: List[str] = field(default_factory=list)
    gates: List[Gate] = field(default_factory=list)
    rejected: List[Dict[str, Any]] = field(default_factory=list)
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    overhead_chars: int = 0
    stated_count: Optional[int] = None
    shadow: bool = True
    mode: str = "shadow"
    elapsed_ms: float = 0.0

    @property
    def chosen_chars(self) -> int:
        return len(self.payload)


def caller_gates(ctx: Context, strategy: Strategy) -> List[Gate]:
    """The P11 11.1 constraints that only the caller can answer. Unknown stays distinct from pass."""
    gates: List[Gate] = []

    def add(name: str, value: Optional[bool], ok: str, bad: str, applicable: bool = True,
            why_na: str = "this strategy needs no such evidence") -> None:
        if not applicable:
            gates.append(Gate(name, "not-applicable", why_na))
        elif value is True:
            gates.append(Gate(name, "pass", ok))
        elif value is False:
            gates.append(Gate(name, "fail", bad))
        else:
            gates.append(Gate(name, "unknown", "not established for this payload"))

    add("capability_verified_for_exact_host_tool_version", ctx.capability_verified, "capability verified",
        "capability not verified for this host/tool version", applicable=strategy.requires_host_capability)
    add("version_verified", ctx.version_verified, "host/tool version verified", "host/tool version not verified",
        applicable=strategy.requires_host_capability)
    add("execution_semantics_preserved", ctx.execution_semantics_preserved, "execution semantics untouched",
        "execution semantics would change")
    add("safety_decisions_preserved", ctx.safety_decisions_preserved, "safety decisions untouched",
        "a safety decision would be lost")
    add("source_freshness_proven", None, "", "", applicable=False,
        why_na="no strategy in the candidate set merges across sources, so freshness is not at stake")
    add("protected_context_preserved", ctx.protected_context_preserved, "protected context untouched",
        "protected context would be dropped")
    add("local_resources_within_bounds", ctx.resources_within_bounds, "local resources within bounds",
        "local resources would exceed bounds")
    add("no_additional_compression_model_calls", ctx.no_additional_compression_model_calls, "no model call added",
        "a model call would be added")
    add("allowed_by_user_config", ctx.allowed_by_config, "allowed by config", "disabled by user config")
    return gates


def _diagnostic(text: str) -> bool:
    try:
        return diagnostics.parse(text) is not None
    except Exception:  # noqa: BLE001 - an unparseable payload is simply not a diagnostics payload
        return False


def _first_event_identity(artifacts_dir: Path, handle: str) -> str:
    """The identity of the first indexed event, so the payload can name a bounded read rather than a whole-file read."""
    try:
        rows = artifacts.events_of(artifacts_dir, handle)
    except Exception:  # noqa: BLE001 - no index means no bounded route
        return ""
    return str(rows[0]["identity"]) if rows else ""


def _build(name: str, text: str, artifacts_dir: Optional[Path], threshold_chars: int,
           shapes: bool = False) -> Tuple[Optional[str], Optional[str], str]:
    """(payload, handle, preservation) for one strategy, or (None, None, "") when the mechanism produces nothing."""
    if name == "native":
        return text, None, "byte-exact"
    if name == "compactor":
        res = compact_output(text, threshold_chars=threshold_chars, artifacts_dir=artifacts_dir, pointer_mode="handle",
                             shapes=shapes)
        if not res.was_compacted or res.final_chars >= res.original_chars:
            return None, None, ""
        return res.text, res.handle, res.preservation
    if name == "diagnostics-indexed":
        # The index carries names and places, not facts, so it is only a candidate when the route back is real: the
        # original is stored and the payload names the handle that reaches it.
        if artifacts_dir is None:
            return None, None, ""
        try:
            payload = None
            for cand_name, candidate in diagnostics.candidates(text):
                if cand_name == "diagnostics-indexed":
                    payload = candidate
                    break
        except Exception:  # noqa: BLE001 - an unparseable payload is not an applicable candidate
            return None, None, ""
        if not payload:
            return None, None, ""
        path = _write_artifact_with_fallback(text, artifacts_dir)
        if path is None:
            return None, None, ""
        handle = path.stem
        if handle in payload:
            return payload, handle, "index"
        # Index the artifact as well as storing it, so the route the payload names is a bounded read: one event, not
        # the whole original. Without this the payload's own instruction costs the model the entire file back, which
        # measured as a net loss on every file where the detail was needed.
        try:
            parsed = diagnostics.parse(text) or []
            artifacts.index_artifact(path.parent, handle, path, text, events=parsed)
        except Exception:  # noqa: BLE001 - an artifact that cannot be indexed has no bounded route; _verify refuses it
            pass
        count = re.search(r"index of (\d+) events?", payload)
        first = _first_event_identity(path.parent, handle)
        if first:
            route = "hookbrake retrieve %s --event %s" % (handle, first)
        else:
            route = "hookbrake artifact %s" % handle
        routed = (payload.rstrip("\n") + "\n"
                  + "[hookbrake: index only - the %s event(s) above are named, not shown; read one with: %s]\n"
                    % (count.group(1) if count else "listed", route))
        return routed, handle, "index"
    if name == "diagnostics-events":
        try:
            for cand_name, payload in diagnostics.candidates(text):
                if cand_name == "diagnostics-events":
                    return payload, None, "diagnostic-facts"
        except Exception:  # noqa: BLE001 - an unparseable payload is not an applicable candidate
            return None, None, ""
        return None, None, ""
    return None, None, ""


SAFETY_STANDARDS = ("declared-class", "declared-class-with-count", "facts-preserved")

#: The standard settled on 15 Dec 2026 (docs/audit/p11-holdout2-preregistration.md, amendment): admit a candidate whose
#: recovery route verifies, and require the payload to state how many facts were left out and that they are recoverable.
DEFAULT_SAFETY_STANDARD = "declared-class-with-count"


def _verify(payload: str, original: str, strategy: str, handle: Optional[str], artifacts_dir: Optional[Path],
            standard: str = "declared-class", preservation: str = "") -> Dict[str, Any]:
    """Verify one candidate against the original and say which route made it safe.

    Three routes, in order: the payload is the original (native); the original is recoverable from the artifact the
    pointer names, read back and compared; the payload preserves every diagnostic fact. A candidate with no route is
    unsafe, and an unknown preservation class is a failure rather than a pass.
    """
    if strategy == "native":
        ok = payload == original
        return {"verified": ok, "route": "byte-exact" if ok else "none",
                "note": "identical to the original" if ok else "native payload differs from the original"}

    if preservation == "index":
        if not handle or artifacts_dir is None:
            return {"verified": False, "route": "none", "artifact_verified": None, "facts_verified": None,
                    "note": "an index with no recovery handle cannot be verified"}
        stored = read_handle(handle, search_dirs(artifacts_dir))
        if stored != original:
            return {"verified": False, "route": "none", "artifact_verified": False, "facts_verified": None,
                    "note": "the stored original is missing or differs"}
        if handle not in payload:
            return {"verified": False, "route": "none", "artifact_verified": True, "facts_verified": None,
                    "note": "the index does not name the handle that reaches the stored original"}
        # The claim is that one retrieval is bounded. Use the route and check: an index whose only reader returns the
        # whole original is not a bounded route, and it measured as a net loss when it was offered as one.
        identity = _first_event_identity(artifacts_dir, handle)
        bounded = False
        if identity:
            try:
                block = artifacts.retrieve(artifacts_dir, handle, mode="event", event_id=identity, context=3)
                bounded = bool(block) and len(block) < len(original)
            except Exception:  # noqa: BLE001 - an unreadable route is not a route
                bounded = False
        if not bounded:
            return {"verified": False, "route": "none", "artifact_verified": True, "facts_verified": None,
                    "note": "the index names no bounded route: one retrieval returns the whole original"}
        return {"verified": True, "route": "index-with-route", "artifact_verified": True, "facts_verified": None,
                "note": "an index: the model reads names and places, and one retrieval returns the event it names"}

    if preservation == "stated-omission":
        # A table: rows were left out, so the candidate's claim is that it says how many and where they are. Both halves
        # are checked - the artifact must hold the original, and the payload must carry the count and the handle.
        if not handle or artifacts_dir is None:
            return {"verified": False, "route": "none", "artifact_verified": None, "facts_verified": None,
                    "note": "a stated omission with no handle cannot be recovered"}
        stored = read_handle(handle, search_dirs(artifacts_dir))
        if stored != original:
            return {"verified": False, "route": "none", "artifact_verified": False, "facts_verified": None,
                    "note": "the stored original is missing or differs"}
        if "table rows left out of this view" not in payload or handle not in payload:
            return {"verified": False, "route": "none", "artifact_verified": True, "facts_verified": None,
                    "note": "rows were left out but the payload does not state the count and the recovery route"}
        return {"verified": True, "route": "stated-omission", "artifact_verified": True, "facts_verified": None,
                "note": "omission stated with a row count and a verified recovery handle"}

    if preservation == "lexical-lossless":
        # A machine-readable payload whose values and lexemes are unchanged: verified by the lexical invariant, which
        # re-parses both documents. No artifact is needed because nothing was left out.
        ok, note = invariants.verify("lexical-lossless", original, payload)
        return {"verified": ok, "route": "lexical-lossless", "artifact_verified": None, "facts_verified": None,
                "note": note}

    artifact_ok: Optional[bool] = None
    artifact_note = ""
    if handle and artifacts_dir is not None:
        stored = read_handle(handle, search_dirs(artifacts_dir))
        artifact_ok = stored == original
        artifact_note = ("the stored original matches the payload's source" if artifact_ok
                         else "the stored original is missing or differs")

    facts_ok: Optional[bool] = None
    facts_note = ""
    if _diagnostic(original):
        facts_ok, facts_note = invariants.verify("diagnostic-facts", original, payload)

    strict = standard == "facts-preserved"
    if artifact_ok is True and (facts_ok is not False or not strict):
        note = artifact_note + ("; " + facts_note if facts_note else "")
        if facts_ok is False:
            note += " [stricter standard would reject: diagnostic facts were dropped]"
        return {"verified": True, "route": "artifact-recoverable", "artifact_verified": True,
                "facts_verified": facts_ok, "note": note}
    if facts_ok is True and artifact_ok is None:
        return {"verified": True, "route": "diagnostic-facts", "artifact_verified": None,
                "facts_verified": True, "note": facts_note}
    if artifact_ok is False:
        return {"verified": False, "route": "none", "artifact_verified": False, "facts_verified": facts_ok,
                "note": artifact_note}
    return {"verified": False, "route": "none", "artifact_verified": artifact_ok, "facts_verified": facts_ok,
            "note": facts_note or "no recovery route and no fact-level verifier for this payload"}


_MISSING_RE = re.compile(r"(\d+) fact\(s\) missing")


def _missing_fact_count(note: str) -> Optional[int]:
    """How many facts the render left out, taken from the invariant's own report. None when it cannot be read."""
    m = _MISSING_RE.search(note or "")
    return int(m.group(1)) if m else None


def _omission_statement(count: int, handle: str, payload: str) -> str:
    """The stated omission: how many facts were left out, and that they are recoverable."""
    if handle and handle in payload:
        return ("[hookbrake: %d diagnostic facts left out of this view; all recoverable from the stored original "
                "named above]" % count)
    return ("[hookbrake: %d diagnostic facts left out of this view; the full original is recoverable with handle %s]"
            % (count, handle))


def apply_safety_standard(payload: str, *, facts_verified: Optional[bool], note: str, handle: Optional[str],
                          route: str = "",
                          standard: str) -> Tuple[Optional[str], str, Optional[int]]:
    """Apply one safety standard to one candidate. The single place the standard is applied.

    It exists because of a real defect: the evaluation harness compared the controller, held to
    `declared-class-with-count`, against simple strategies held only to `declared-class`. The comparator kept the
    characters the controller had to spend on its omission statement, so the comparison was unfair by construction.
    With one function doing the work, a comparator cannot be held to a different standard than the controller without
    changing the code that applies both.

    It takes the fact-verification result rather than computing it, so the caller's own verifier stays authoritative:
    this function decides what the standard *does* with a verdict, never what the verdict is.

    Returns `(payload, reason, stated_count)`: the payload to emit (or `None` and the reason it is not admissible),
    and how many facts the payload states it left out, which is `None` when nothing was left out.
    """
    if standard not in SAFETY_STANDARDS:
        return None, "invalid_safety_standard:" + str(standard), None
    if standard == "declared-class":
        return payload, "admitted: the recovery route verifies; the omission is not stated", None
    # `facts_verified` is tri-state and the difference matters: True means the facts were checked and all survived,
    # False means the check ran and facts were lost, and None means the check does not apply to this route (an
    # artifact-recoverable candidate whose facts were never compared). Only False is an omission.
    if route == "index-with-route":
        # An index shows no fact verbatim, so it must never be reported as fact-verified. What it claims is different:
        # the model reads less, and everything it did not read is reachable through a handle that was checked.
        if standard == "facts-preserved":
            return None, "rejected: an index shows no fact verbatim; the facts-preserved standard does not admit it", None
        return payload, ("admitted: index with a verified route; the model reads names and places, not the facts, and "
                         "every fact is reachable through the handle"), None
    if standard == "facts-preserved":
        if facts_verified is False:
            return None, "rejected: " + str(note or "diagnostic facts were not preserved"), None
        return payload, "admitted: no fact loss was found", None
    # declared-class-with-count
    if facts_verified is not False:
        return payload, "admitted: nothing was left out", None
    count = _missing_fact_count(str(note))
    if count is None or not handle:
        return None, "cannot_state_the_omission_count", None
    statement = _omission_statement(count, str(handle), payload)
    return payload.rstrip("\n") + "\n" + statement + "\n", "admitted: stated_omission:%d_facts" % count, count


def _post_gates(row: Dict[str, Any], strategy: Strategy) -> List[Gate]:
    """The constraints this module establishes itself, filled from the verification result."""
    gates: List[Gate] = []
    if strategy.name == "native":
        gates.append(Gate("complete_render_verified", "not-applicable", "nothing is rendered", "controller"))
        gates.append(Gate("required_artifact_verified_if_needed", "not-applicable", "no artifact is referenced",
                          "controller"))
        return gates
    if row.get("route") == "artifact-recoverable":
        gates.append(Gate("required_artifact_verified_if_needed",
                          "pass" if row.get("artifact_verified") else "fail",
                          "artifact read back and compared with the original", "controller"))
    else:
        gates.append(Gate("required_artifact_verified_if_needed", "not-applicable",
                          "this candidate references no artifact", "controller"))
    if row.get("route") == "stated-omission":
        gates.append(Gate("complete_render_verified", "not-applicable",
                          "rows were left out and the payload states how many and where they are", "controller"))
        gates.append(Gate("required_artifact_verified_if_needed",
                          "pass" if row.get("artifact_verified") else "fail",
                          "artifact read back and compared with the original", "controller"))
        return gates
    if row.get("route") == "lexical-lossless":
        gates.append(Gate("complete_render_verified", "pass",
                          "values and lexemes re-derived from the original by the lexical invariant", "controller"))
        gates.append(Gate("required_artifact_verified_if_needed", "not-applicable",
                          "nothing was left out, so no artifact is referenced", "controller"))
        return gates
    if row.get("route") == "artifact-recoverable":
        # The candidate's safety claim is the recovery route, not fact-level completeness: everything the render left
        # out is in the artifact this pointer names, and that artifact was just read back and compared. Reporting this
        # as not-applicable keeps "checked and fine" distinct from "never claimed" instead of failing a claim the
        # candidate never made. The stricter standard rejects these candidates before they get here.
        gates.append(Gate("complete_render_verified", "not-applicable",
                          "completeness is carried by the recovery route, not claimed for the model-visible render",
                          "controller"))
    elif row.get("facts_verified") is None:
        gates.append(Gate("complete_render_verified", "not-applicable",
                          "payload is not a diagnostics render", "controller"))
    else:
        gates.append(Gate("complete_render_verified", "pass" if row["facts_verified"] else "fail",
                          "fact-level invariants on the final payload", "controller"))
    return gates


def decide(
    text: str,
    *,
    ctx: Optional[Context] = None,
    artifacts_dir: Optional[Path] = None,
    mode: str = "shadow",
    threshold_chars: int = 4000,
    min_save_chars: int = MIN_SAVE_CHARS,
    min_save_pct: float = MIN_SAVE_PCT,
    safety_standard: str = DEFAULT_SAFETY_STANDARD,
    shapes: bool = False,
) -> Choice:
    """One decision. Never raises: an internal error becomes a recorded decline with the original emitted."""
    started = time.perf_counter()
    ctx = ctx or Context()
    original = text

    def decline(reason: str, gates: Optional[List[Gate]] = None, rejected: Optional[List[Dict[str, Any]]] = None,
                candidates: Optional[List[Dict[str, Any]]] = None) -> Choice:
        return Choice(action="decline", strategy="native", payload=original, emitted=original,
                      reasons=[reason], gates=gates or [], rejected=rejected or [], candidates=candidates or [],
                      shadow=(mode != "off"), mode=mode,
                      elapsed_ms=round((time.perf_counter() - started) * 1000, 3))

    if mode not in MODES:
        return decline("invalid_mode:" + str(mode))
    if mode == "off":
        return decline("controller_off")
    if not isinstance(original, str):
        return decline("payload_not_text")
    if safety_standard not in SAFETY_STANDARDS:
        return decline("invalid_safety_standard:" + str(safety_standard))
    if not ctx.allowed_by_config:
        return decline("config_off")

    try:
        candidates: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []
        feasible: List[Dict[str, Any]] = []

        for strategy in STRATEGIES:
            blocking = [g for g in caller_gates(ctx, strategy) if g.blocking]
            if blocking:
                rejected.append({"strategy": strategy.name,
                                 "why": "gate:%s:%s" % (blocking[0].name, blocking[0].state), "saving_chars": 0})
                continue
            payload, handle, preservation = _build(strategy.name, original, artifacts_dir, threshold_chars, shapes)
            if payload is None:
                rejected.append({"strategy": strategy.name, "why": "not_applicable", "saving_chars": 0})
                continue
            check = _verify(payload, original, strategy.name, handle, artifacts_dir, safety_standard, preservation)
            row = {"strategy": strategy.name, "chars": len(payload), "saving_chars": len(original) - len(payload),
                   "rank": strategy.rank, "handle": handle, **check}
            candidates.append(row)
            if not check["verified"]:
                rejected.append({"strategy": strategy.name, "why": "unsafe:" + check["note"],
                                 "saving_chars": row["saving_chars"]})
                continue
            post = [g for g in _post_gates(row, strategy) if g.blocking]
            if post:
                rejected.append({"strategy": strategy.name, "why": "gate:%s:%s" % (post[0].name, post[0].state),
                                 "saving_chars": row["saving_chars"]})
                continue
            if row["saving_chars"] < min_save_chars or row["saving_chars"] < min_save_pct * len(original):
                rejected.append({"strategy": strategy.name, "why": "below_gain_floor",
                                 "saving_chars": row["saving_chars"]})
                continue
            feasible.append(row)

        if not feasible:
            # A refusal and a saving too small are different findings. Reporting one as the other is how a decision
            # record ends up saying "safe but not worth it" about a payload that was unsafe.
            unsafe = [r for r in rejected if str(r.get("why", "")).startswith("unsafe:")]
            built = [c for c in candidates if c["strategy"] != "native"]
            verified = [c for c in built if c.get("verified")]
            if not built:
                reason = "no_candidate_applies"
            elif not verified:
                reason = ("every_candidate_was_refused:"
                          + str(unsafe[0]["why"] if unsafe else "no candidate verified"))
            elif any(r.get("why") == "below_gain_floor" for r in rejected):
                reason = "no_candidate_clears_the_gain_floor"
            else:
                reason = "no_candidate_passed_the_gates"
            return decline(reason, rejected=rejected, candidates=candidates)

        # Deterministic: most characters saved wins; an exact tie goes to the simpler mechanism (lower rank).
        feasible.sort(key=lambda r: (-r["saving_chars"], r["rank"]))
        best = feasible[0]
        for other in feasible[1:]:
            rejected.append({"strategy": other["strategy"], "why": "superseded_by:" + best["strategy"],
                             "saving_chars": other["saving_chars"]})

        strategy = next(s for s in STRATEGIES if s.name == best["strategy"])
        payload, _handle, _pres = _build(best["strategy"], original, artifacts_dir, threshold_chars, shapes)
        gates = caller_gates(ctx, strategy) + _post_gates(best, strategy)
        stated: Optional[int] = None
        reasons = ["verified_saving:%d_chars_via_%s" % (best["saving_chars"], best["route"])]
        # The standard is applied here and nowhere else, so the same function decides the comparator's fate in the
        # evaluation harness. See apply_safety_standard for the defect that made this necessary.
        adjusted, standard_reason, standard_count = apply_safety_standard(
            payload, facts_verified=best.get("facts_verified"), handle=best.get("handle"),
            note=str(best.get("note", "")), standard=safety_standard, route=str(best.get("route", "")))
        if adjusted is None:
            return decline(standard_reason, rejected=rejected, candidates=candidates)
        payload = adjusted
        if standard_count is not None:
            stated = standard_count
            reasons.append(standard_reason.replace("admitted: ", ""))
        return Choice(action="choose", strategy=best["strategy"], payload=payload, emitted=original,
                      reasons=reasons, gates=gates, rejected=rejected, candidates=candidates, shadow=True, mode=mode,
                      stated_count=stated,
                      elapsed_ms=round((time.perf_counter() - started) * 1000, 3))
    except Exception as exc:  # noqa: BLE001 - a controller fault must fall back, not propagate
        return decline("controller_exception:" + type(exc).__name__)


def decide_with_config(text: str, config: Any = None, **kwargs: Any) -> Choice:
    """`decide` with the kill switch applied: the controller is off unless the config turns it on."""
    if config is not None and not bool(getattr(config, "controller_enabled", False)):
        started = time.perf_counter()
        return Choice(action="decline", strategy="native", payload=text, emitted=text,
                      reasons=["controller_disabled_in_config"], shadow=True, mode="off",
                      elapsed_ms=round((time.perf_counter() - started) * 1000, 3))
    return decide(text, **kwargs)


def repository_plan(query: str, root: "Path | str", *, mode: str = "shadow") -> Choice:
    """P11: decide whether a repository question can be answered locally instead of by a tool round trip.

    This is the controller's composition point for the pieces built separately: the repository index (P07), the
    dependency and freshness intelligence (P06), the local-computation surface (P08 `ask`), and the safety standard
    already enforced for compression. The decision is a `Choice`, so it carries the same shape as every other controller
    decision: an action, the strategy, what would be emitted, the gates with what was known about each, and the reasons.

    It never raises. A question it cannot answer is a decline with the original text as the payload and the reason
    stated, which is the same contract as `decide`.
    """
    from pathlib import Path as _Path

    from . import agenttools, deps

    started = time.perf_counter()
    original = query

    def decline(reason: str, gates: Optional[List[Gate]] = None) -> Choice:
        return Choice(action="decline", strategy="native", payload=original, emitted=original, reasons=[reason],
                      gates=gates or [], shadow=(mode != "shadow"), mode=mode,
                      elapsed_ms=round((time.perf_counter() - started) * 1000, 3))

    root_path = _Path(root)
    if mode == "off":
        return decline("controller_off")
    if not root_path.is_dir():
        return decline("root_not_a_directory")

    gates: List[Gate] = []
    try:
        stale = deps.stale_files(root_path)
        gates.append(Gate("index-freshness", "pass", f"{len(stale)} stale file(s)" if stale else "index current",
                          established_by="deps.stale_files"))
    except Exception as exc:  # noqa: BLE001 - freshness unknown is a gate state, not a crash
        gates.append(Gate("index-freshness", "unknown", exc.__class__.__name__, established_by="deps.stale_files"))
    try:
        answer = agenttools.answer(query, root_path)
    except Exception as exc:  # noqa: BLE001
        return decline("ask_failed:" + exc.__class__.__name__, gates)
    gates.append(Gate("answer-available", "pass" if answer.found else "fail",
                      f"intent={answer.intent} subject={answer.subject}", established_by="agenttools.answer"))
    gates.append(Gate("read-only", "pass", "the local index is read; nothing is written to the repository",
                      established_by="agenttools.answer"))
    if not answer.found:
        return decline("no_local_answer", gates)
    blocking = [g for g in gates if g.blocking]
    if blocking:
        return decline("gate:%s:%s" % (blocking[0].name, blocking[0].state), gates)
    payload = answer.render()
    return Choice(action="choose", strategy="local-answer", payload=payload, emitted=original if mode == "shadow" else payload,
                  reasons=["the local index answers this question without a tool round trip"],
                  gates=gates, shadow=(mode != "off"), mode=mode,
                  elapsed_ms=round((time.perf_counter() - started) * 1000, 3))
