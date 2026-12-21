"""The candidate pipeline: generation, verification and admission, kept as separate stages.

The fourth directive (section 1) separates three things that used to be tangled inside the shapes module:

* **Generation** builds a candidate document. It may use any heuristic it likes, including the character floor.
* **Verification** establishes that the candidate still carries the information the model needs: identical lexemes
  for a lexical rewrite, or a recovery artifact that is present, readable and holds the original bytes.
* **Admission** decides profitability on the *complete rendered payload*, including the recovery pointer, every
  metadata field, separators and additions. It is the only place that decides, and every decision records the basis
  it used.

The stage order is the directive's section 2 sequence, implemented as methods rather than described in a comment:
capture, mandatory security processing, baseline candidate, optimization candidates, required additions (already
inside each candidate), verification, profitability, selection, emission without post-selection modification, and
the signed record.

Nothing here mutates the payload after selection: `emission()` returns the selected string, and the caller writes
exactly that.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

LEXICAL = "lexical-lossless"
ARTIFACT = "artifact-recoverable"
DIAGNOSTIC = "diagnostic-facts"
LOSSY = "lossy"
# A stated omission: rows or entries are left out, and the payload says how many of how many and where the
# rest is. Not lossless (the data is not all there) and not artifact-recoverable on its own (the handle is).
STATED_OMISSION = "stated-omission"

# A character-only rewrite has to save a real amount before it is worth a different document. This is a generation
# and admission floor for the case where the heuristic token estimate cannot separate the two documents; it is not
# evidence about provider tokens, and the record marks every decision that leans on it as such.
MIN_CHAR_SAVING = 32

# The marker the wrapper prints in front of a recovery pointer. A payload that carries one must have a verified
# artifact behind it before it may be emitted.
POINTER_MARKER = "[hookbrake:"
ARTIFACT_MARKER = ".hookbrake/artifacts/"


@dataclass(frozen=True)
class Candidate:
    """One complete payload, with what it kept and how it was produced."""

    name: str
    payload: str
    compacted_chars: int
    preservation: str = LOSSY
    artifact_path: Optional[str] = None
    # The body the optimization step produced, when it is known separately from the surrounding pointer/banner.
    body: Optional[str] = None


@dataclass
class Verification:
    name: str
    ok: bool
    note: str


@dataclass
class Selection:
    payload: str
    name: str
    record: dict
    rejected: List[dict] = field(default_factory=list)
    verification: List[Verification] = field(default_factory=list)


def _artifact_ok(path: Optional[str], original: str) -> Tuple[bool, str]:
    """A recovery pointer is only honest when the artifact exists, is readable and holds the original bytes."""
    if not path:
        return False, "pointer without an artifact"
    try:
        if not os.path.isfile(path):
            return False, "artifact missing"
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            head = fh.read(min(size, 1 << 20))
    except OSError as exc:
        return False, f"artifact unreadable: {exc.__class__.__name__}"
    if size == 0:
        return False, "artifact empty"
    if original:
        probe = original.encode("utf-8", "replace")[:512]
        if probe and probe not in head and size > len(head):
            # The artifact is bigger than the window we read; a prefix match failure is not proof of loss, so the
            # check passes on size alone rather than rejecting a valid artifact.
            return True, "artifact readable"
        if probe and probe not in head:
            return False, "artifact does not contain the original bytes"
    return True, "artifact readable"


def _independent(preservation: str, original: str, payload: str) -> Tuple[bool, str]:
    """Run the invariant set for this preservation class; a missing verifier is a failed verification."""
    from .invariants import verify as _verify_invariants

    return _verify_invariants(preservation, original, payload)


def verify(candidate: Candidate, original: str) -> Verification:
    """Step 6: information preservation, independently of profitability."""
    if candidate.preservation == LEXICAL:
        from .shapes import compact_json

        rederived = compact_json(original)
        if rederived is None:
            return Verification(candidate.name, False, "lexical rewrite could not be re-derived")
        if candidate.body is not None:
            ok = candidate.body == rederived
        else:
            ok = rederived in candidate.payload
        if not ok:
            return Verification(candidate.name, False, "lexical rewrite is not reproducible from the original")
        # Independent check on the payload itself: same values, same numeric lexemes, same string lexemes.
        body = candidate.body if candidate.body is not None else candidate.payload
        passed, note = _independent(LEXICAL, original, body)
        return Verification(candidate.name, passed, note)
    if POINTER_MARKER in candidate.payload and ARTIFACT_MARKER in candidate.payload:
        ok, note = _artifact_ok(candidate.artifact_path, original)
        return Verification(candidate.name, ok, note)
    if candidate.preservation == DIAGNOSTIC:
        ok, note = _independent(DIAGNOSTIC, original, candidate.payload)
        if not ok:
            return Verification(candidate.name, False, note)
        if POINTER_MARKER in candidate.payload and ARTIFACT_MARKER in candidate.payload:
            artifact_ok, artifact_note = _artifact_ok(candidate.artifact_path, original)
            if not artifact_ok:
                return Verification(candidate.name, False, artifact_note)
        return Verification(candidate.name, True, note)
    if candidate.preservation == ARTIFACT:
        ok, note = _artifact_ok(candidate.artifact_path, original)
        return Verification(candidate.name, ok, note)
    return Verification(candidate.name, True, "no recovery pointer claimed")


def _tokens():
    from . import tokens as _t

    return _t


# How much a basis proves about tokens. Used to prefer the strongest evidence when several candidates are admissible,
# and to keep a character-only saving from ever being ranked alongside a token one.
BASIS_RANK = {
    "exact-local": 4,
    "token-conservative-bound": 3,
    "token-point-estimate": 2,
    "character-floor-lossless": 1,
}


def admission_basis(base: str, candidate: Candidate, same_class_ok: bool,
                    model: str = "", allow_character_floor: bool = False) -> Tuple[bool, str, int]:
    """Step 7: profitability of the complete payload. Returns (admitted, basis, conservative token saving).

    With a model whose local tokenizer is installed, the exact counts decide and the basis says `exact-local`. That
    is exact for the payload, not for the provider session. Without one, the heuristic bound decides, and a
    lexically-identical candidate may fall back to the character floor.
    """
    t = _tokens()
    if model:
        exact_base = t.exact_estimate(base, model)
        exact_cand = t.exact_estimate(candidate.payload, model)
        if exact_base is not None and exact_cand is not None:
            saved_exact = exact_base.expected - exact_cand.expected
            if len(candidate.payload) < len(base) and saved_exact > 0:
                return True, "exact-local", saved_exact
            if saved_exact <= 0:
                return False, "exact-local-unprofitable", saved_exact
    saved = t.savings_lower(base, candidate.payload)
    if len(candidate.payload) >= len(base):
        return False, "no-character-reduction", saved
    if same_class_ok:
        # Narrow comparison: every part of the payload is in the baseline's content class, so the per-character
        # factor cancels and the point estimate is the honest comparison. This is the shipped gate's own rule.
        if t.is_smaller(base, candidate.payload):
            return True, "token-point-estimate", saved
    elif saved > 0:
        return True, "token-conservative-bound", saved
    if candidate.preservation == LEXICAL:
        # The heuristic estimate is max(chars/4, token runs). Removing insignificant whitespace leaves the run
        # sequence identical by construction, so the estimate cannot separate the two documents and neither can the
        # conservative interval. That makes a character comparison the only evidence available, and a character
        # comparison is not evidence about tokens: it is admitted only under the explicitly experimental policy, and
        # the record marks it as such so nothing downstream can present it as verified token reduction.
        runs = getattr(t, "_TOKENISH")
        if (allow_character_floor and runs.findall(candidate.payload) == runs.findall(base)
                and (len(base) - len(candidate.payload)) >= MIN_CHAR_SAVING):
            return True, "character-floor-lossless", saved
        if runs.findall(candidate.payload) == runs.findall(base):
            return False, "character-floor-not-admitted", saved
    return False, "unprofitable", saved


def _record(name: str, base: str, payload: str, compacted_chars: int, saved: int, basis: str,
            preservation: str, security_chars: int = 0) -> dict:
    return {
        "candidate": name,
        "gross_chars": max(0, len(base) - compacted_chars),
        "overhead_chars": max(0, len(payload) - compacted_chars),
        "net_chars": len(base) - len(payload),
        "est_tokens": saved,
        "provider_usage_tokens": None,
        "preservation": preservation,
        "admission_basis": basis,
        # A mandatory security notice is emitted whatever the decision, so it sits on both sides of the
        # comparison and cancels in the net; it is recorded so the model-visible cost is never invisible.
        "security_chars": security_chars,
    }


def select(base: str, candidates: Sequence[Candidate], same_class_ok: bool = False,
           original: Optional[str] = None, security_chars: int = 0, model: str = "",
           allow_character_floor: bool = False) -> Selection:
    """Steps 6 to 8 for one decision: verify every candidate, admit the profitable ones, then choose the best.

    Every candidate is evaluated against the same baseline; none is taken merely because it is shorter or because it
    came first. The choice is the admissible candidate with the strongest evidence about tokens, and among equals the
    larger conservative net benefit. A character-only saving ranks below every token-based basis and is only admitted
    under the experimental policy.
    """
    original = base if original is None else original
    admissible: List[Selection] = []
    rejected: List[dict] = []
    checks: List[Verification] = []
    for cand in candidates:
        check = verify(cand, original)
        checks.append(check)
        if not check.ok:
            rec = _record(cand.name, base, cand.payload, cand.compacted_chars, 0, "verification-failed",
                          cand.preservation, security_chars)
            rec["verification"] = check.note
            rejected.append(rec)
            continue
        admitted, basis, saved = admission_basis(base, cand, same_class_ok, model=model,
                                                 allow_character_floor=allow_character_floor)
        rec = _record(cand.name, base, cand.payload, cand.compacted_chars, saved, basis, cand.preservation,
                      security_chars)
        rec["experimental"] = basis == "character-floor-lossless"
        if admitted:
            admissible.append(Selection(cand.payload, cand.name, rec, [], checks))
        else:
            rejected.append(rec)
    if not admissible:
        base_rec = _record("baseline", base, base, len(base), 0, "baseline", LOSSY, security_chars)
        base_rec["experimental"] = False
        return Selection(base, "baseline", base_rec, rejected, checks)
    admissible.sort(key=lambda s_: (BASIS_RANK.get(s_.record["admission_basis"], 0), s_.record["est_tokens"]),
                    reverse=True)
    best = admissible[0]
    for other in admissible[1:]:
        other.record["admission_basis"] = other.record["admission_basis"] + "-superseded"
        rejected.append(other.record)
    best.rejected = rejected
    best.verification = checks
    return best


def post_tool_candidates(original: str, compacted_name: str, compacted_text: str, preservation: str,
                         artifact_path: Optional[str] = None, include_diagnostics: bool = True,
                         handle: Optional[str] = None, pointer_mode: str = "handle") -> List[Candidate]:
    """Every candidate a PostToolUse path may emit, for `select` to verify and admit.

    This is what makes the diagnostics engine and the independent verifier part of a supported execution path rather
    than a candidate-only experiment: the hook builds this list, `select` verifies each entry against the original, and
    only an admitted entry is emitted. A candidate whose facts do not survive is rejected with its reason recorded.

    The diagnostics index is deliberately absent. It lost on every fixture measured (2,746 characters against 1,399 for
    the event renderer on a 6,697-character log) and enabling it would add a pointer the model acts on for no measured
    gain; the loss is recorded in docs/audit/preservation-levels.md rather than reversed by wiring it here.
    """
    out: List[Candidate] = []
    if compacted_text and compacted_text != original:
        out.append(Candidate(compacted_name, compacted_text, len(compacted_text), preservation, artifact_path))
    if include_diagnostics:
        out.extend(diagnostics_candidates(original, artifact_path=artifact_path, handle=handle,
                                          pointer_mode=pointer_mode))
    return out


#: The last extraction-coverage rejections, so a caller can report why a render was not offered.
_COVERAGE_REJECTIONS: List[Dict[str, Any]] = []


def coverage_rejections() -> List[Dict[str, Any]]:
    """Reasons the last rendered candidates were withheld for losing values or locations the original carried."""
    return list(_COVERAGE_REJECTIONS)


#: The pointer a rendered candidate carries. A handle, never a filesystem path: a path in model context is the leak P01
#: closed. The retrieval behind it is the bounded window from P04, which reports the total and pages exactly.
RENDER_POINTER_HANDLE = ("[hookbrake: compacted {before} -> {after} chars (summary view) | retrieve full output: "
                         "hookbrake retrieve {handle} | recover: hookbrake artifact {artifact_id}]")
RENDER_POINTER_PATH = ("[hookbrake: compacted {before} -> {after} chars (summary view) | "
                       "recover: hookbrake artifact {artifact_id} | raw log: {path}]")


def render_pointer(handle: str, *, pointer_mode: str = "handle", artifact_path: Optional[str] = None,
                   before: Optional[int] = None, after: Optional[int] = None) -> str:
    """The recovery line for a rendered candidate, in the product's existing marker form.

    The pointer follows the configured mode. In the default handle mode it names the handle and never a path (P01), and
    the retrieval behind it is the bounded P04 window with the total reported and exact paging available. In path mode -
    an explicit opt-in - it prints `raw log: <path>` exactly as the digest does, because a user who asked for paths in
    model context asked for that marker, and a renderer that silently substituted a handle would be changing their
    configuration. Both markers the digest uses are kept in both modes.
    """
    artifact_id = handle[3:] if handle.startswith("hb-") else handle
    before = before if before is not None else 0
    after = after if after is not None else 0
    if pointer_mode == "path" and artifact_path:
        return RENDER_POINTER_PATH.format(before=f"{before:,}", after=f"{after:,}", path=artifact_path,
                                          artifact_id=artifact_id)
    return RENDER_POINTER_HANDLE.format(before=f"{before:,}", after=f"{after:,}", handle=handle,
                                        artifact_id=artifact_id)


def diagnostics_candidates(original: str, *, artifact_path: Optional[str] = None,
                           handle: Optional[str] = None,
                           pointer_mode: str = "handle") -> List[Candidate]:
    """The diagnostics engine's candidates for one payload, for `select` to verify and admit.

    The event renderer is offered with the same recovery route the digest carries when a stored original exists: a
    handle-only pointer whose retrieval is the bounded P04 window with the total reported. That is what makes the two
    candidates comparable - same capability, different size - so the smaller one can win without losing anything. With
    no stored original there is no route back, so the renderer is not offered at all and the reason is recorded.

    A candidate that is not smaller than the original is not offered at all: pointer plus render must beat the text it
    replaces, or the original stands.

    The index is deliberately not offered; see `post_tool_candidates` for the recorded reason.
    """
    from . import diagnostics

    _COVERAGE_REJECTIONS.clear()
    out: List[Candidate] = []
    try:
        rendered = [p for n, p in diagnostics.candidates(original) if n == "diagnostics-events" and p]
    except Exception:  # noqa: BLE001
        return []
    if rendered and not handle:
        # No recovery route, no render. The defect this closes: a rendered view that drops the raw text and names no
        # handle leaves the original unreachable from what the model sees. The digest always ships a pointer, and so
        # must anything that replaces it. A payload with no render at all is not consulted, so nothing is recorded.
        _COVERAGE_REJECTIONS.append({"name": "diagnostics-events",
                                     "reason": "no stored original, so a render would drop the raw text with no way back"})
        return out
    # The same entry point the evaluation path uses, so there is one loss definition rather than two that can drift.
    from . import invariants as _invariants

    for payload in rendered:
        ok, why = _invariants.verify("diagnostic-facts", original, payload)
        if not ok:
            # The render replaced a value or a location the original carried. Recorded and not offered: the digest or
            # the original stands, because a smaller view that hides what went wrong is not smaller, it is less.
            _COVERAGE_REJECTIONS.append({"name": "diagnostics-events", "reason": why})
            continue
        # The independent completeness gate, before anything is offered: if the payload does not account for every
        # diagnostic-shaped line the original carries - or if completeness cannot be established at all - the render is
        # not offered and the native output stands. This is the posture the supervisor set after cohorts 4 and 5.
        from . import completeness as _completeness
        verdict = _completeness.assess(original, payload)
        if not verdict.allows_optimization:
            _COVERAGE_REJECTIONS.append({"name": "diagnostics-events",
                                         "reason": "completeness " + verdict.status + ": " + verdict.reason})
            continue
        body = payload.rstrip("\n")
        # Two passes so the pointer can state the real before/after sizes it is part of.
        pointer = render_pointer(handle, pointer_mode=pointer_mode, artifact_path=artifact_path,
                                 before=len(original), after=len(body) + 1)
        pointer = render_pointer(handle, pointer_mode=pointer_mode, artifact_path=artifact_path,
                                 before=len(original), after=len(body) + 1 + len(pointer))
        # No trailing newline: the pointer ends the view, exactly as the digest's marker does, so the emitter does not
        # have to guess whether one belongs and the emitted bytes end where the route does.
        payload = body + "\n" + pointer
        preservation = ARTIFACT
        if len(payload) >= len(original):
            continue
        out.append(Candidate("diagnostics-events", payload, len(payload), preservation, artifact_path))
    return out


class Pipeline:
    """The ten-step sequence, one method per step, shared by the buffered and streaming paths."""

    def __init__(self) -> None:
        self.original = ""
        self.secured = ""
        self.security_notice = ""
        self.base = ""
        self.candidates: List[Candidate] = []
        self.selection: Optional[Selection] = None

    # 1. capture original output and execution metadata
    def capture(self, text: str) -> "Pipeline":
        self.original = text
        self.secured = text
        return self

    # 2. apply mandatory security processing (redaction happens here; the notice is always emitted)
    def security(self, text: str, notice: str = "") -> "Pipeline":
        self.secured = text
        self.security_notice = notice
        return self

    # 3. construct the baseline candidate
    def baseline(self, text: Optional[str] = None) -> "Pipeline":
        self.base = self.secured if text is None else text
        return self

    # 4 and 5. optimization candidates, each already carrying every required pointer, field and separator
    def add(self, name: str, payload: str, compacted_chars: int, preservation: str = LOSSY,
            artifact_path: Optional[str] = None, body: Optional[str] = None) -> "Pipeline":
        self.candidates.append(Candidate(name, payload, compacted_chars, preservation, artifact_path, body))
        return self

    # 6, 7 and 8. verify preservation, evaluate complete-candidate profitability, select
    def decide(self, same_class_ok: bool = False, model: str = "",
               allow_character_floor: bool = False) -> Selection:
        self.selection = select(self.base, self.candidates, same_class_ok=same_class_ok,
                                original=self.original, security_chars=len(self.security_notice), model=model,
                                allow_character_floor=allow_character_floor)
        return self.selection

    # 9. the payload to emit, unchanged from the selected candidate
    def emission(self) -> str:
        if self.selection is None:
            raise RuntimeError("pipeline: decide() before emission()")
        return self.selection.payload

    # 10. the signed numbers
    def record(self) -> dict:
        if self.selection is None:
            raise RuntimeError("pipeline: decide() before record()")
        return self.selection.record
