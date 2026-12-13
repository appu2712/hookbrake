"""Parser completeness, checked against the original text rather than against the events already extracted.

The gap this closes: a verifier that compares a transformation with the events the parser produced can only prove
internal consistency. If the parser never recognised a diagnostic region, that region was never in the event list, so
the verifier agreed with a transformation that silently dropped it. The check therefore runs on the *original* text:

* every event the parser extracted must still be represented in the transformed text (by identity, else by location);
* every line of the original that looks like a diagnostic but that no event accounts for must still appear in the
  transformed text, verbatim once stripped. If it does not, the transformation is incomplete and must be rejected.

`verify` returns a report rather than raising, so a caller can record why it rejected a transformation instead of
serving one it cannot vouch for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Sequence

_DIAGNOSTIC_HINT = re.compile(
    r"(?:\b(?:error|errors|fatal|panic|exception|warning|warn|failed|failure|FAILED|ERROR|WARNING)\b"
    r"|Traceback \(most recent call last\)|error\[E\d+\]|assert|AssertionError|exit status [1-9])")


@dataclass
class CompletenessReport:
    complete: bool
    events_checked: int = 0
    missing_events: List[str] = field(default_factory=list)
    unrecognised_lines: int = 0
    missing_unrecognised: List[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "complete": self.complete,
            "events_checked": self.events_checked,
            "missing_events": self.missing_events[:20],
            "unrecognised_lines": self.unrecognised_lines,
            "missing_unrecognised": self.missing_unrecognised[:20],
            "reason": self.reason,
        }


def _event_key(event) -> str:
    identity = getattr(event, "identity", "") or ""
    if identity:
        return identity
    loc = getattr(event, "location", None)
    if loc is not None and getattr(loc, "path", ""):
        line = getattr(loc, "line", 0) or 0
        return f"{loc.path}:{line}" if line else loc.path
    return ""


def _normalise(line: str) -> str:
    return " ".join(line.split())


def verify(original: str, transformed: str, events: Sequence) -> CompletenessReport:
    """Whether `transformed` still represents everything diagnostic in `original`."""
    if not original:
        return CompletenessReport(True, reason="nothing to preserve")
    report = CompletenessReport(complete=True)
    report.events_checked = len(events)
    flat_transformed = _normalise(transformed)

    for event in events:
        key = _event_key(event)
        if not key:
            continue
        if _normalise(key) not in flat_transformed:
            report.missing_events.append(key)
    if report.missing_events:
        report.complete = False
        report.reason = (f"{len(report.missing_events)} extracted diagnostic event(s) are absent from the "
                         f"transformed text; the transformation must be rejected")

    accounted_norm = [_normalise(_event_key(e)) for e in events if _event_key(e)]
    for line in original.splitlines():
        stripped = line.strip()
        if not stripped or not _DIAGNOSTIC_HINT.search(stripped):
            continue
        norm = _normalise(stripped)
        if any(norm in acc or acc in norm for acc in accounted_norm if acc):
            continue  # the parser accounted for this line
        report.unrecognised_lines += 1
        if norm not in flat_transformed:
            report.missing_unrecognised.append(stripped[:200])
    if report.missing_unrecognised:
        report.complete = False
        report.reason = (f"{len(report.missing_unrecognised)} diagnostic line(s) that no parser recognised are absent "
                         f"from the transformed text; unrecognised diagnostic regions must be preserved or the "
                         f"transformation rejected")
    elif not report.reason:
        report.reason = (f"all {report.events_checked} extracted events are represented and all "
                         f"{report.unrecognised_lines} unrecognised diagnostic lines are preserved")
    return report


def is_complete(original: str, transformed: str, events: Sequence) -> bool:
    return verify(original, transformed, events).complete
