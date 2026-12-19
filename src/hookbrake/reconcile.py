"""Reconcile a collector's usage total against the provider's own reported usage for the same session.

This is the check that proves a collector. It is not the bill check: on a flat-rate plan there is no per-token bill,
and `usage_collect.RECONCILIATION` records that separately as blocked.

Three outcomes per field, and the middle one matters most:

* equal -> reconciled.
* different -> a difference with its delta, which has to be explained before the collector is trusted.
* unknown on either side -> NOT COMPARABLE. An unknown is never treated as a zero difference, because that would
  report "reconciled" for a field nobody reported.

The session under test must be one the wrapper actually ran. A hand-made transcript proves the parser and not the
pipeline, so `source` is recorded on the report and the caller is expected to pass a real session id.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from .usage import Usage

FIELDS = ("fresh_input", "cache_read", "cache_write", "output")


@dataclass(frozen=True)
class FieldDiff:
    field: str
    collector: Optional[int]
    provider: Optional[int]
    status: str              # "reconciled" | "different" | "not-comparable"
    delta: Optional[int] = None


@dataclass(frozen=True)
class Report:
    session_id: str
    source: str
    fields: List[FieldDiff]
    reconciled: bool
    notes: str = ""

    @property
    def differences(self) -> List[FieldDiff]:
        return [f for f in self.fields if f.status == "different"]

    @property
    def not_comparable(self) -> List[FieldDiff]:
        return [f for f in self.fields if f.status == "not-comparable"]


class ProviderUsageMissing(RuntimeError):
    """The provider side of a reconciliation was absent, so nothing can be reconciled.

    Raised by `reconcile(strict=True)`. A missing provider figure is not a zero difference, and a harness that accepts
    None silently reports a comparison it never made.
    """


def reconcile(collector: Usage, provider: Usage, *, session_id: str, source: str,
              strict: bool = False) -> Report:
    diffs: List[FieldDiff] = []
    for name in FIELDS:
        a = getattr(collector, name)
        b = getattr(provider, name)
        if a is None or b is None:
            diffs.append(FieldDiff(name, a, b, "not-comparable"))
        elif a == b:
            diffs.append(FieldDiff(name, a, b, "reconciled", 0))
        else:
            diffs.append(FieldDiff(name, a, b, "different", a - b))
    reconciled = not any(f.status != "reconciled" for f in diffs)
    note = ""
    if not reconciled:
        missing = [f.field for f in diffs if f.status == "not-comparable"]
        differing = [f.field for f in diffs if f.status == "different"]
        parts = []
        if differing:
            parts.append("differs on " + ", ".join(differing))
        if missing:
            parts.append("not comparable on " + ", ".join(missing) + " (unknown is not a zero difference)")
        note = "; ".join(parts)
    report = Report(session_id=session_id, source=source, fields=diffs, reconciled=reconciled, notes=note)
    if strict and report.not_comparable:
        missing = ", ".join(f.field for f in report.not_comparable)
        raise ProviderUsageMissing(
            f"no provider figure for {missing} in session {session_id}; a missing figure is not a zero difference")
    return report
