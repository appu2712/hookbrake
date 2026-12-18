"""Structured diagnostic extraction: the failures, not the log around them.

A failing test run or build is mostly noise. What an agent acts on is a small set of diagnostic events, each with an
identity, a status, the values it disagreed about, and a place in the source. This module extracts those events from
the tools that produce most of that noise, then renders them back as a compact table that keeps every fact.

Design rules, from the fourth directive's section 6:

* **Events are structured, not trimmed text.** Each event carries identity, status, message, expected and actual
  values, source location, the phase it belongs to, and a cause when the tool chains one.
* **Aggregation is exact.** Two events are duplicates only when every field matches; anything that differs stays.
* **Progress is aggregated, not dropped.** A repeated progress line becomes first, last and a count.
* **Templates are factored losslessly.** Messages that differ only in an identifier become one template plus the
  identifiers, so nothing is lost and the repetition is not paid for.
* **Unknown formats fall back to native.** `parse` returns None when no extractor recognises the text, and the caller
  keeps the original bytes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import re  # noqa: E402

_PROGRESS = re.compile(r"^\s*(?:\[\s*\d+%\]|\(\d+/\d+\)|Compiling |Downloading |Building |"
                       r"Collecting |Installing |Resolving |Fetching |Creating |Waiting )")

FAIL = "fail"
ERROR = "error"
WARN = "warn"

# Which tool produced an event, and the phase of the run it belongs to.
PHASES = ("collect", "build", "test", "lint")


# The event model and the tool parsers now live in `hookbrake.parsers`, one module per tool. This module keeps the
# rendering, aggregation and verification that every parser shares, and re-exports the model so existing callers and
# tests do not need to move.
from .parsers.base import clean as _clean  # noqa: E402
from .parsers import (  # noqa: E402
    PARSERS,
    DiagnosticEvent,
    Excerpt,
    Frame,
    Location,
    ParseResult,
    parse as parse_events,
)


def parse(text: str) -> Optional[List[DiagnosticEvent]]:
    """Events from the first parser that recognises the text, or None when the format is unknown.

    None is the contract for "leave this alone": a caller must fall back to the native output rather than render a
    table that says less than the log did.
    """
    result = parse_events(text)
    return None if result is None else result.events


def parse_detailed(text: str) -> Optional[ParseResult]:
    """The parse with the parser that claimed it and the confidence it reported."""
    return parse_events(text)


def aggregate(events: Sequence[DiagnosticEvent]) -> List[Tuple[DiagnosticEvent, int]]:
    """Exact duplicate aggregation: identical events collapse with a count, and nothing else does."""
    counts: Dict[Tuple, int] = {}
    first: Dict[Tuple, DiagnosticEvent] = {}
    order: List[Tuple] = []
    for ev in events:
        k = ev.key()
        if k not in counts:
            counts[k] = 0
            first[k] = ev
            order.append(k)
        counts[k] += 1
    return [(first[k], counts[k]) for k in order]


def progress_summary(text: str) -> Tuple[int, str, str]:
    """(count, first line, last line) for repeated progress lines, which carry no diagnostic content."""
    lines = [ln for ln in _clean(text) if _PROGRESS.match(ln)]
    if len(lines) < 3:
        return 0, "", ""
    return len(lines), lines[0].strip(), lines[-1].strip()


@dataclass
class Group:
    """A set of events that share a complete structure, with the variables that differ between them.

    Grouping is deterministic and structural (fifth directive, section 6): every field except the ones declared
    variable here must match exactly, so two events are never grouped because their first line looks alike.
    """

    template: str
    signature: Tuple
    members: List[DiagnosticEvent] = field(default_factory=list)
    variables: List[Dict[str, str]] = field(default_factory=list)
    reliable: bool = True
    reason: str = ""


def _template_of(message: str) -> str:
    return re.sub(r"0x[0-9a-f]+|[0-9]+", "{n}", message)


def _signature(ev: DiagnosticEvent) -> Tuple:
    """Everything that must match for two events to share a template."""
    return (ev.tool, ev.status, ev.kind, ev.code, ev.phase,
            ev.location.path, bool(ev.location.line), ev.cause)


def _variables(ev: DiagnosticEvent, template: str) -> Optional[Dict[str, str]]:
    """The variable values for one member, or None when they cannot be extracted reliably."""
    out: Dict[str, str] = {"identity": ev.identity, "expected": ev.expected or "", "actual": ev.actual or ""}
    if template == ev.message:
        out["fragment"] = ""
        return out
    pattern = "^" + "(.+?)".join(re.escape(part) for part in template.split("{n}")) + "$"
    m = re.match(pattern, ev.message, re.S)
    if not m:
        return None
    out["fragment"] = "|".join(m.groups())
    return out


def group_events(events: Sequence[DiagnosticEvent]) -> List[Group]:
    """Group structurally identical events; a group of one is left as itself, in its original position.

    Ordering is preserved: groups are emitted in the position of their first member, and every member keeps its place
    so the original sequence can be reconstructed and checked.
    """
    buckets: Dict[Tuple, Group] = {}
    order: List[Tuple] = []
    for ev in events:
        template = _template_of(ev.message)
        sig = _signature(ev) + (template,)
        if sig not in buckets:
            buckets[sig] = Group(template=template, signature=sig)
            order.append(sig)
        group = buckets[sig]
        variables = _variables(ev, template)
        if variables is None:
            group.reliable = False
            group.reason = f"variables not extractable for {ev.identity or ev.location.render()}"
            variables = {"identity": ev.identity, "expected": ev.expected or "", "actual": ev.actual or "",
                         "fragment": ev.message}
        group.members.append(ev)
        group.variables.append(variables)
    return [buckets[sig] for sig in order]


def reconstruct(groups: Sequence[Group]) -> List[DiagnosticEvent]:
    """Rebuild the event sequence from the groups, in the original order."""
    return [ev for group in groups for ev in group.members]


def verify_reconstruction(groups: Sequence[Group], events: Sequence[DiagnosticEvent]) -> Tuple[bool, str]:
    """Every member must be reproducible from its group's template plus its variables, in the same order."""
    rebuilt_events = reconstruct(groups)
    if len(rebuilt_events) != len(events):
        return False, f"{len(events) - len(rebuilt_events)} events lost in grouping"
    for group in groups:
        if not group.reliable:
            return False, group.reason
        for ev, variables in zip(group.members, group.variables):
            rebuilt = group.template
            if "{n}" in group.template:
                parts = variables.get("fragment", "").split("|")
                for frag in parts:
                    rebuilt = rebuilt.replace("{n}", frag, 1)
            if rebuilt != ev.message:
                return False, f"template does not reproduce {ev.identity or ev.location.render()!r}"
            if variables.get("identity", ev.identity) != ev.identity:
                return False, f"identity not preserved for {ev.identity!r}"
    if [e.key() for e in rebuilt_events] != [e.key() for e in events]:
        return False, "event order changed by grouping"
    return True, "every member reconstructs from its template and variables, in order"


def _group_line(group: Group) -> str:
    """One template line with every member's variables spelled out.

    The variables are what make the members different events rather than repetitions, so they are printed: the
    identity when there is one, the varying fragment when there is not, and the expected/actual pair whenever the
    group's members disagree about it. Printing only the identities would drop the values the agent acts on.
    """
    if len(group.members) == 1:
        return group.members[0].render()
    expected_varies = len({v.get("expected", "") for v in group.variables}) > 1
    actual_varies = len({v.get("actual", "") for v in group.variables}) > 1
    members = []
    for ev, variables in zip(group.members, group.variables):
        label = ev.identity or variables.get("fragment") or ev.location.render() or "?"
        extras = []
        if expected_varies or actual_varies:
            extras.append(f"expected {variables.get('expected', '')!r}, actual {variables.get('actual', '')!r}")
        loc = ev.location.render()
        if loc and loc not in label:
            extras.append(loc)
        members.append(label + (f" ({'; '.join(extras)})" if extras else ""))
    status = group.members[0].status
    return f"{status} {len(group.members)} share: {group.template} :: " + ", ".join(members)


def factor_templates(events: Sequence[DiagnosticEvent]) -> List[str]:
    """One line per structurally shared template, with every member's identity or varying fragment listed.

    Grouping is rejected for a group whose variables cannot be extracted, which falls back to per-event lines rather
    than to a template that would have lost them.
    """
    lines: List[str] = []
    for group in group_events(list(events)):
        if not group.reliable:
            lines.extend(ev.render() for ev in group.members)
            continue
        lines.append(_group_line(group))
    return lines


def qualify_identities(text: str, events: Sequence[DiagnosticEvent]) -> List[DiagnosticEvent]:
    """Give every event the fully qualified test id the original carries for it.

    The pytest parser reads the header line `___ test_alpha ___` before the summary line that names the file, so the
    first failure rendered as `id=test_alpha` while the second rendered as `id=tests/test_mod.py::test_gamma`. Under the
    per-location rule that is a real loss - the first failure's place in the tree was dropped - and the old bulk rule
    never noticed because one location had survived. One rule for every event: if the original names a qualified id
    ending in this event's short id, render the qualified id.
    """
    from dataclasses import replace

    qualified: Dict[str, str] = {}
    for m in re.finditer(r"^(?:FAILED\s+)?([\w./\\-]+\.\w{1,5})::(\S+)", text, re.M):
        qualified.setdefault(m.group(2), m.group(1) + "::" + m.group(2))
    out: List[DiagnosticEvent] = []
    for ev in events:
        identity = getattr(ev, "identity", "") or ""
        if identity and "::" not in identity and identity in qualified:
            ev = replace(ev, identity=qualified[identity])
        out.append(ev)
    return out


def render(text: str, events: Sequence[DiagnosticEvent], *, templates: bool = True) -> str:
    """A compact, complete rendering of the extracted events, in the canonical `[hbdiag]` form.

    The form is deliberately parseable by `parsers.hbdiag`, so a rendered candidate can be read back and compared with
    the original's facts. A rendering that could not be read back could not be verified.
    """
    from .parsers.hbdiag import render_group_line, render_line

    events = qualify_identities(text, events)
    groups = group_events(events)
    lines: List[str] = []
    for group in groups:
        if templates and len(group.members) > 1 and group.reliable:
            lines.append(render_group_line(group.members[0].status, group.members[0].tool,
                                           group.template, group.members))
        else:
            lines.extend(render_line(ev) for ev in group.members)
    counts = _status_counts(events)
    head = (f"[hookbrake diagnostics] {len(events)} events ("
            + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())) + ")")
    return "\n".join([head] + lines + _cause_lines(events) + _failed_lines(events) + _detail_lines(text)
                      + _location_lines(text) + _summary_lines(text))


def _cause_lines(events: Sequence[DiagnosticEvent]) -> List[str]:
    """The causal chain, verbatim, for any event whose exception was raised while handling another.

    Item 5 asks for causes to be verified, and a render that showed `RuntimeError` and `ValueError` as two unrelated
    failures would be telling the reader something false about how the program failed. The marker text is copied from
    the original rather than reconstructed, so the direction of the chain is the original's own statement.
    """
    out: List[str] = []
    for ev in events:
        if ev.cause:
            out.append(f"cause: {ev.cause}")
    return out


#: pytest's failure location line, e.g. `tests/test_blueprints.py:260: Failed`.
_LOCATION_RE = re.compile(r"^[\w./\\-]+\.\w{1,5}:\d+: ")


def _location_lines(text: str) -> List[str]:
    """The original's `file:line: status` failure locations, verbatim, because that is where a reader goes next.

    The event fields carry `at=` only when the extractor found a location; when it did not, the view would otherwise
    drop the one thing a reader needs to open the failure. Copied unchanged rather than reconstructed.
    """
    seen = set()
    out: List[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not _LOCATION_RE.match(stripped) or stripped in seen:
            continue
        seen.add(stripped)
        out.append(stripped)
    if not out:
        return []
    return ["", "failure locations (verbatim, from the original):"] + out


#: pytest's outcome tally, e.g. `===== 1 failed, 59 passed in 0.36s =====` or `59 passed in 0.36s`.
_SUMMARY_RE = re.compile(r"^[=\s]*\d+ (?:passed|failed|error|skipped|xfailed|xpassed|warning)", re.IGNORECASE)


def _summary_lines(text: str) -> List[str]:
    """The original's pytest outcome tally, verbatim: how many passed, not only how many failed.

    The render's head counts the events the parser extracted, which are failures. Without the tally the view answers
    "what failed" and not "did the rest pass", and that second question is what a reader asks next. Copied unchanged
    from the original rather than recomputed, because the pass count is not something the parser extracted.
    """
    seen = set()
    out: List[str] = []
    for line in text.splitlines():
        stripped = line.rstrip()
        if not _SUMMARY_RE.match(stripped) or stripped in seen:
            continue
        seen.add(stripped)
        out.append(stripped)
    if not out:
        return []
    return ["", "outcome tally (verbatim, from the original):"] + out


def _detail_lines(text: str) -> List[str]:
    """The original's pytest detail lines, verbatim, because they are what a reader and a grep reach for.

    `E   ` lines are pytest's canonical detail form - the expected/actual text, the assertion, the exception - and the
    event fields (`e=`, `a=`, `at=`) carry their values in a compact form the reader cannot grep for. Reconstructing
    them from the fields would be inventing text, so they are copied from the original unchanged, deduplicated in
    order. No cap: a cap would make the anchor disappear for whatever fell past it, and the size bound is enforced
    where it belongs - a render that is not smaller than the text it replaces is not offered.
    """
    seen = set()
    out: List[str] = []
    for line in text.splitlines():
        if not line.lstrip().startswith("E   "):
            continue
        line = line.rstrip()
        if line in seen:
            continue
        seen.add(line)
        out.append(line)
    if not out:
        return []
    return ["", "E lines (verbatim, for grep):"] + out


def _failed_lines(events: Sequence[DiagnosticEvent]) -> List[str]:
    """Every distinct failing identity as a canonical `FAILED <identity>` line, because tools and people grep for it.

    A render that named failing tests only inside its own grouped form would drop the anchor every pytest user and every
    grep expression relies on. The identities are the parser's, unchanged; only the line form is canonical.

    Every identity is emitted, with no cap. A cap would mean that past some number of failures the anchor silently stops
    existing for the ones past the line - exactly the class of loss this directive exists to prevent - and the size
    bound is already enforced elsewhere: a render that is not smaller than the text it replaces is not offered at all.
    """
    ids: List[str] = []
    seen = set()
    for ev in events:
        if ev.status not in ("fail", "error") or not ev.identity or ev.identity in seen:
            continue
        seen.add(ev.identity)
        ids.append(ev.identity)
    if not ids:
        return []
    return ["", "FAILED (canonical form, for grep):"] + ["FAILED " + i for i in ids]


def candidate_native(text: str, events: Sequence[DiagnosticEvent]) -> Tuple[str, str]:
    """The baseline: the original bytes, always present so the controller compares against it."""
    return "native", text


def candidate_duplicates(text: str, events: Sequence[DiagnosticEvent]) -> Tuple[str, str]:
    """Exact duplicate aggregation only: identical events collapse with a count, nothing else changes."""
    from .parsers.hbdiag import render_line

    agg = aggregate(events)
    head = f"[hookbrake diagnostics] {len(events)} events, {len(agg)} distinct after exact duplicate aggregation"
    body = [render_line(ev) + (f"  x{count}" if count > 1 else "") for ev, count in agg]
    return "diagnostics-duplicates", "\n".join([head] + body)


def candidate_progress(text: str, events: Sequence[DiagnosticEvent]) -> Tuple[str, str]:
    """Events plus the progress aggregation, with repeated progress lines reduced to first, last and count."""
    from .parsers.hbdiag import render_line

    agg = aggregate(events)
    body = [render_line(ev) + (f"  x{count}" if count > 1 else "") for ev, count in agg]
    count, first, last = progress_summary(text)
    if count:
        body.append(f"progress: {count} lines, {first!r} .. {last!r}")
    return "diagnostics-progress", "\n".join([f"[hookbrake diagnostics] {len(events)} events"] + body)


def candidate_templates(text: str, events: Sequence[DiagnosticEvent]) -> Tuple[str, str]:
    """Structurally grouped templates, verified by reconstruction before the candidate is offered."""
    groups = group_events(events)
    ok, _note = verify_reconstruction(groups, events)
    if not ok:
        return "diagnostics-templates", candidate_duplicates(text, events)[1]
    return "diagnostics-templates", render(text, events, templates=True)


def candidate_summary(text: str, events: Sequence[DiagnosticEvent]) -> Tuple[str, str]:
    """One line per event, no grouping: the compact structured view."""
    from .parsers.hbdiag import render_line

    counts = _status_counts(events)
    head = (f"[hookbrake diagnostics] {len(events)} events: "
            + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
    return "diagnostics-summary", "\n".join([head] + [render_line(ev) for ev in events])


def candidate_indexed(text: str, events: Sequence[DiagnosticEvent]) -> Tuple[str, str]:
    """An index view: identity and place only, for when the agent will retrieve detail selectively."""
    head = f"[hookbrake diagnostics] index of {len(events)} events (retrieve by identity for detail)"
    lines = [f"{i + 1}. {ev.status} {ev.identity or ev.location.render()} @{ev.location.render()}"
             for i, ev in enumerate(events)]
    return "diagnostics-indexed", "\n".join([head] + lines)


def _status_counts(events: Sequence[DiagnosticEvent]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for ev in events:
        out[ev.status] = out.get(ev.status, 0) + 1
    return out


# Template factoring is a mechanism of its own, and the sixth directive requires each mechanism to be evaluated
# separately. Before this flag existed, the `template-factoring` arm and the `diagnostic-engine` arm both reached the
# templates through `compact_shapes` and were therefore the same arm. The harness turns this off for every arm that
# does not declare template factoring, so the arm is now a real configuration rather than a label.
TEMPLATES_ENABLED = True


def candidates(text: str, templates: Optional[bool] = None) -> List[Tuple[str, str]]:
    """Every applicable candidate, for the centralised controller to evaluate against the same baseline.

    The native text is included as the baseline candidate, so a caller that hands the whole list to the controller
    cannot accidentally omit it. Unknown formats produce nothing at all, which is how the native output survives.
    """
    events = parse(text)
    if not events:
        return []
    # Two mechanisms, two names. The four renderers this used to return (templates, summary, progress, duplicates)
    # produced byte-identical bodies on both fixtures in the corpus and differed only in a header line of 29 to 48
    # characters, so four rows would have measured the header. Named for what they do: one indexed candidate, one
    # event renderer. The event renderer states the counts in its header, which is the header that carried the most.
    use_templates = TEMPLATES_ENABLED if templates is None else templates
    events_candidate = (candidate_templates(text, events) if use_templates else candidate_summary(text, events))
    return [
        candidate_native(text, events),
        candidate_indexed(text, events),
        ("diagnostics-events", events_candidate[1]),
    ]


INDEX_HEADER = "index of"


def _index_entries(rendered: str) -> Optional[Tuple[int, List[str]]]:
    """(claimed count, listed entries) for an index candidate, or None when this is not one."""
    lines = rendered.splitlines()
    if not lines or INDEX_HEADER not in lines[0]:
        return None
    m = re.search(r"index of (\d+) events", lines[0])
    if not m:
        return None
    entries = [line.split(". ", 1)[1] for line in lines[1:] if re.match(r"^\d+\. ", line)]
    return int(m.group(1)), entries


def index_verifiable(original: str, rendered: str, artifact_text: Optional[str]) -> Tuple[bool, str]:
    """Whether an index candidate can be admitted on evidence rather than on trust.

    An index points at detail it does not carry, so three things have to hold before it may replace the output:
    the header's count matches what it lists and what the original actually contains; every entry names something
    that exists in the original; and the artifact a reader would retrieve holds the original bytes, so the detail
    behind each reference is actually available. Without all three it is a pointer to nothing.
    """
    parsed = _index_entries(rendered)
    if parsed is None:
        return False, "not an index candidate"
    claimed, entries = parsed
    events = parse(original)
    if not events:
        return False, "the original could not be parsed, so the index cannot be checked"
    if claimed != len(entries):
        return False, f"the header claims {claimed} events but lists {len(entries)}"
    if claimed != len(events):
        return False, f"the header claims {claimed} events; the original parses to {len(events)}"
    # An entry is "<severity> <identity> @<location>". The location is what the original must contain: the identity
    # is the parser's own naming, which the original text does not necessarily spell out.
    missing = [e for e in entries if e.split("@")[-1].strip() not in original]
    if missing:
        return False, f"{len(missing)} entr(y/ies) name something the original does not contain: {missing[:2]!r}"
    if not artifact_text:
        return False, "no artifact holds the original, so the referenced detail cannot be retrieved"
    if original not in artifact_text:
        return False, "the artifact does not hold the original bytes"
    return True, f"{claimed} events, all named in the original, detail retrievable from the artifact"


def facts_preserved(original: str, rendered: str, artifact_text: Optional[str] = None) -> Tuple[bool, str]:
    """Verification: re-parse the candidate and compare its facts with the original's, as multisets.

    Delegates to `invariants.diagnostic_invariants`, which reads the candidate's own bytes rather than trusting the
    renderer: a candidate that dropped an event, changed an expected value or invented one fails here.
    """
    from .invariants import diagnostic_invariants

    if _index_entries(rendered) is not None:
        # An index is verified against its references and its artifact, not against a re-parse of itself: it carries
        # identities and locations, not the facts behind them.
        return index_verifiable(original, rendered, artifact_text)
    ok, reason, _checks = diagnostic_invariants(original, rendered)
    return ok, reason
