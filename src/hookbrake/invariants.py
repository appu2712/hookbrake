"""Independent information-preservation verification, one invariant set per optimization engine.

The rule this module exists for (fifth directive, section 7): a candidate is checked against the *original structured
representation*, not against the transformation's own opinion of itself. Each verifier here re-derives the facts from
the original bytes by a different route than the engine that produced the candidate, and compares structures rather
than searching for substrings.

A verifier returns `(ok, reason)`. When it cannot complete the check it returns False with the reason, because
"incomplete" and "preserved" must not look the same to a caller.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
import re
from typing import Dict, List, Optional, Tuple


@dataclass
class Invariant:
    name: str
    ok: bool
    detail: str = ""


def _diag_facts(text: str) -> Optional[List[dict]]:
    """The facts one side carries, with identities qualified by that side's own text.

    Qualification happens per side, from the side's own bytes, so the comparison never credits a candidate for a place
    it dropped: a candidate that keeps only `test_alpha` and no path cannot qualify it, while the original can, and the
    missing place shows up as a missing fact. Without this, rendering the qualified id made the render disagree with the
    original about the identity of the same failure - two spellings of one fact, compared as two facts.
    """
    from .diagnostics import qualify_identities
    from .parsers import parse

    result = parse(text, minimum=1)
    if result is None:
        return None
    return [ev.facts() for ev in qualify_identities(text, result.events)]


#: A payload that declares itself an index of events. The detector lives here, with the verifier, because the thing
#: being decided is "which check applies to this payload" - and that decision must not be made by the code that built
#: the payload. It used to live in `diagnostics`, next to the renderer, which meant the generator chose which check
#: judged it. The check was independent; the choice was not.
INDEX_HEADER = "index of"


def index_entries(rendered: str) -> Optional[Tuple[int, List[str]]]:
    """(claimed count, listed entries) for an index candidate, or None when this is not one."""
    lines = (rendered or "").splitlines()
    if not lines or INDEX_HEADER not in lines[0]:
        return None
    m = re.search(r"index of (\d+) events", lines[0])
    if not m:
        return None
    entries = [line.split(". ", 1)[1] for line in lines[1:] if re.match(r"^\d+\. ", line)]
    return int(m.group(1)), entries


def index_verifiable(original: str, rendered: str, artifact_text: Optional[str]) -> Tuple[bool, str]:
    """Whether an index candidate can be admitted on evidence rather than on trust.

    An index points at detail it does not carry, so three things have to hold before it may replace the output: the
    header's count matches what it lists and what the original actually contains; every entry names something that
    exists in the original; and the artifact a reader would retrieve holds the original bytes, so the detail behind
    each reference is actually available. Without all three it is a pointer to nothing.
    """
    parsed = index_entries(rendered)
    if parsed is None:
        return False, "not an index candidate"
    claimed, entries = parsed
    from .parsers import parse

    result = parse(original)
    events = result.events if result is not None else None
    if not events:
        return False, "the original could not be parsed, so the index cannot be checked"
    if claimed != len(entries):
        return False, f"the header claims {claimed} events but lists {len(entries)}"
    if claimed != len(events):
        return False, f"the header claims {claimed} events; the original parses to {len(events)}"
    # An entry is "<severity> <identity> @<location>". The location is what the original must contain: the identity is
    # the parser's own naming, which the original text does not necessarily spell out.
    missing = [e for e in entries if e.split("@")[-1].strip() not in original]
    if missing:
        return False, f"{len(missing)} entr(y/ies) name something the original does not contain: {missing[:2]!r}"
    if not artifact_text:
        return False, "no artifact holds the original, so the referenced detail cannot be retrieved"
    if original not in artifact_text:
        return False, "the artifact does not hold the original bytes"
    return True, f"{claimed} events, all named in the original, detail retrievable from the artifact"


def diagnostic_invariants(original: str, candidate: str,
                          artifact_text: Optional[str] = None) -> Tuple[bool, str, List[Invariant]]:
    """Re-parse both sides and compare the facts as multisets.

    The candidate is parsed by the same parser registry as the original, but from the candidate's own bytes: a
    candidate that dropped a failure, changed an expected value or lost a location produces a different fact
    multiset. Counting rather than searching means a value that appears once in the original and twice in the
    candidate is also caught.
    """
    # One loss definition, read from the original's own text, before any parsing. A parser that never saw a shape
    # cannot defend it, and cohort 6 found exactly that: Jest expected/actual pairs, cargo panic sites, traceback
    # frames and FAILED identities all went missing while this function reported the payload verified. The text check
    # runs first and can only make the verdict stricter.
    # Which check applies is decided here, by the oracle, from the candidate's own text. An index is verified as an
    # index - count, references, and an artifact that really holds the original - and never as a fact render.
    if index_entries(candidate) is not None:
        ok, reason = index_verifiable(original, candidate, artifact_text)
        return ok, reason, [Invariant("index-verifiable", ok, reason)]

    from .coverage import extraction_coverage
    _cov = extraction_coverage(original, candidate)

    want = _diag_facts(original)
    got = _diag_facts(candidate)
    if want is None:
        return False, "original produced no diagnostic events", [Invariant("parse-original", False, "no events")]
    if got is None:
        # Still report the text check when it ran and failed: the two are different findings and the caller reads both.
        detail = "candidate could not be re-parsed as diagnostics"
        if not _cov.ok:
            detail = "text coverage: " + _cov.reason + "; " + detail
        return False, detail, [Invariant("parse-candidate", False)]
    checks: List[Invariant] = []
    if not _cov.ok:
        # Recorded, not returned early: the parse comparison still runs, because its count is what the controller
        # states when it discloses an omission. Returning here lost that count and turned a stated-omission route into
        # a bare refusal - the stricter rule silently removing the disclosure it was meant to protect.
        checks.append(Invariant("loss-definition", False, "text coverage: " + _cov.reason))

    def counts(facts: List[dict]) -> Dict[tuple, int]:
        out: Dict[tuple, int] = {}
        for f in facts:
            key = (f["identity"], f["status"], f["expected"], f["actual"], f["location"], f["code"])
            out[key] = out.get(key, 0) + 1
        return out

    want_counts, got_counts = counts(want), counts(got)
    missing = {k: n - got_counts.get(k, 0) for k, n in want_counts.items() if got_counts.get(k, 0) < n}
    checks.append(Invariant("event-facts-present", not missing,
                            "" if not missing else f"{len(missing)} fact(s) missing, first {next(iter(missing))!r}"))
    extra = {k: n - want_counts.get(k, 0) for k, n in got_counts.items() if want_counts.get(k, 0) < n}
    checks.append(Invariant("no-invented-facts", not extra,
                            "" if not extra else f"{len(extra)} fact(s) not in the original, first {next(iter(extra))!r}"))
    order_ok = [f["identity"] for f in got] == [f["identity"] for f in want] or \
               sorted(f["identity"] for f in got) == sorted(f["identity"] for f in want)
    checks.append(Invariant("order-representable", order_ok, "" if order_ok else "event order changed"))
    ok = all(c.ok for c in checks)
    return ok, ("every diagnostic fact preserved" if ok else "; ".join(c.detail for c in checks if not c.ok)), checks


def json_invariants(original: str, candidate: str) -> Tuple[bool, str, List[Invariant]]:
    """Every numeric lexeme, string escape and the key order, compared as written.

    The comparison is on the raw text of the numbers and strings, not on parsed values, because the point of the
    lexical engine is that `1.5000` stays `1.5000`.
    """
    import re

    num = re.compile(r"(?<![A-Za-z0-9_])-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")
    strx = re.compile(r'"(?:[^"\\]|\\.)*"')
    try:
        a, b = json.loads(original), json.loads(candidate)
    except ValueError as exc:
        return False, f"not valid JSON: {exc}", [Invariant("parse", False, str(exc))]
    checks: List[Invariant] = []
    checks.append(Invariant("same-value", a == b, "" if a == b else "parsed values differ"))
    checks.append(Invariant("same-numeric-lexemes", num.findall(original) == num.findall(candidate),
                            "" if num.findall(original) == num.findall(candidate) else "a numeric lexeme changed"))
    checks.append(Invariant("same-string-lexemes", strx.findall(original) == strx.findall(candidate),
                            "" if strx.findall(original) == strx.findall(candidate) else "a string lexeme changed"))
    ok = all(c.ok for c in checks)
    return ok, ("every lexeme and value preserved" if ok else "; ".join(c.detail for c in checks if not c.ok)), checks


def text_invariants(original: str, candidate: str) -> Tuple[bool, str, List[Invariant]]:
    """For retrieval and source views: the candidate must be a contiguous slice of the original."""
    if not candidate:
        return False, "empty candidate", [Invariant("non-empty", False)]
    ok = candidate in original
    return ok, ("contiguous slice of the original" if ok else "candidate is not a slice of the original"), \
        [Invariant("slice-of-original", ok)]


_VERIFIERS = {
    "diagnostic-facts": diagnostic_invariants,
    "lexical-lossless": json_invariants,
    "retrieved-slice": text_invariants,
}


def verify(preservation: str, original: str, candidate: str) -> Tuple[bool, str]:
    """Run the invariant set for a preservation class. An unknown class is a failed verification, not a pass."""
    fn = _VERIFIERS.get(preservation)
    if fn is None:
        return False, f"no verifier for preservation class {preservation!r}"
    ok, reason, _checks = fn(original, candidate)
    return ok, reason
