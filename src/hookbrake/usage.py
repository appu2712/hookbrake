"""One model-request usage record, with "not reported" kept distinct from zero.

Every number is either a non-negative int or ``None``. ``None`` means the source did not report it; it never means
zero, and an aggregate that includes an unknown stays unknown or carries its coverage. The reason is the audit's
accounting finding A6: a Claude log without input usage used to be reported as ``input_tokens = 0``, which then
flowed into the project report and the budget as if the session had been free.

A record also names its ``source`` and its ``coverage``:

* ``source``: ``provider`` (a number the provider reported), ``log`` (a number read from a host session log),
  ``estimated`` (a local estimate, never a bill), ``unknown``.
* ``coverage``: ``complete`` (every billed category reported), ``partial`` (some reported, some missing),
  ``unknown`` (nothing reported).

Prices are applied only to a complete record. A partial record prices as ``None``, so a dollar total is never
presented over incomplete coverage.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, Optional

SCHEMA_VERSION = 1

SOURCES = ("provider", "log", "estimated", "unknown")
COVERAGES = ("complete", "partial", "unknown")


def _count(name: str, value: Any) -> Optional[int]:
    """A count is a non-negative int, or None for "not reported". Anything else is a programming error."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a non-negative int or None, got {value!r}")
    if value < 0:
        raise ValueError(f"{name} must not be negative, got {value!r}")
    return value


def _soft_int(value: Any) -> Optional[int]:
    """Lenient read for log parsing: anything that is not a plain non-negative int becomes None (unknown)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if value >= 0 and value == value and value != float("inf") else None
    return None


@dataclass(frozen=True)
class Usage:
    """Billed categories for one request. Missing stays missing."""

    fresh_input: Optional[int] = None
    cache_read: Optional[int] = None
    cache_write: Optional[int] = None
    output: Optional[int] = None
    reasoning: Optional[int] = None  # subset of output where the provider reports it that way
    total: Optional[int] = None
    source: str = "unknown"
    coverage: str = "unknown"
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        for name in ("fresh_input", "cache_read", "cache_write", "output", "reasoning", "total"):
            object.__setattr__(self, name, _count(name, getattr(self, name)))
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, got {self.source!r}")
        if self.coverage not in COVERAGES:
            raise ValueError(f"coverage must be one of {COVERAGES}, got {self.coverage!r}")

    # -- derived -----------------------------------------------------------
    @property
    def input_known(self) -> bool:
        return self.fresh_input is not None

    @property
    def input_total(self) -> Optional[int]:
        """Fresh + cache read + cache write, or None when any input category is unreported."""
        parts = (self.fresh_input, self.cache_read, self.cache_write)
        if any(p is None for p in parts):
            return None
        return sum(parts)  # type: ignore[arg-type]

    @property
    def complete(self) -> bool:
        return self.coverage == "complete"

    def priced(self, usd_per_mtok: Dict[str, float]) -> Optional[float]:
        """Dollar cost, or None unless the record is complete and every needed price is a finite non-negative number."""
        if not self.complete:
            return None
        need = {"fresh_input": "input", "cache_read": "cached_input", "output": "output"}
        rates: Dict[str, float] = {}
        for field, price_key in need.items():
            rate = usd_per_mtok.get(price_key)
            if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate < 0 or rate != rate:
                return None
            rates[field] = float(rate)
        cost = 0.0
        for field, rate in rates.items():
            value = getattr(self, field)
            if value is None:
                return None
            cost += value * rate / 1e6
        return round(cost, 6)

    def merged(self, other: "Usage") -> "Usage":
        """Sum two records. A field is summed only when both sides report it; otherwise it stays unknown."""
        def add(a: Optional[int], b: Optional[int]) -> Optional[int]:
            return None if a is None or b is None else a + b

        coverage = "complete" if self.complete and other.complete else (
            "unknown" if self.coverage == "unknown" and other.coverage == "unknown" else "partial")
        return Usage(
            fresh_input=add(self.fresh_input, other.fresh_input),
            cache_read=add(self.cache_read, other.cache_read),
            cache_write=add(self.cache_write, other.cache_write),
            output=add(self.output, other.output),
            reasoning=add(self.reasoning, other.reasoning),
            total=add(self.total, other.total),
            source=self.source if self.source == other.source else "unknown",
            coverage=coverage,
        )

    def as_dict(self) -> Dict[str, Any]:
        return {
            "fresh_input": self.fresh_input,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "output": self.output,
            "reasoning": self.reasoning,
            "total": self.total,
            "source": self.source,
            "coverage": self.coverage,
            "schema_version": self.schema_version,
        }


UNKNOWN = Usage()


def from_codex_total(total: Dict[str, Any]) -> Usage:
    """Usage from a Codex rollout ``total_token_usage`` block (missing fields stay unknown)."""
    if not isinstance(total, dict):
        return UNKNOWN
    fresh = _soft_int(total.get("input_tokens"))
    cached = _soft_int(total.get("cached_input_tokens"))
    out = _soft_int(total.get("output_tokens"))
    reasoning = _soft_int(total.get("reasoning_output_tokens"))
    total_tokens = _soft_int(total.get("total_tokens"))
    # Codex reports input_tokens inclusive of cached tokens; split it so fresh + cached does not double count.
    if fresh is not None and cached is not None:
        fresh = max(0, fresh - cached)
    parts = (fresh, cached, out)
    coverage = "complete" if all(p is not None for p in parts) else (
        "unknown" if all(p is None for p in parts) else "partial")
    return Usage(fresh_input=fresh, cache_read=cached, cache_write=0 if cached is not None else None,
                 output=out, reasoning=reasoning, total=total_tokens, source="log", coverage=coverage)


def from_claude_usage(usage: Dict[str, Any]) -> Usage:
    """Usage from one Claude Code assistant ``message.usage`` block.

    Claude reports ``input_tokens``, ``cache_read_input_tokens``, ``cache_creation_input_tokens`` and
    ``output_tokens``. A field the log does not carry stays None; the record is then partial and never priced.
    """
    if not isinstance(usage, dict):
        return UNKNOWN
    fresh = _soft_int(usage.get("input_tokens"))
    cache_read = _soft_int(usage.get("cache_read_input_tokens"))
    cache_write = _soft_int(usage.get("cache_creation_input_tokens"))
    out = _soft_int(usage.get("output_tokens"))
    parts = (fresh, cache_read, cache_write, out)
    coverage = "complete" if all(p is not None for p in parts) else (
        "unknown" if all(p is None for p in parts) else "partial")
    total = None
    if coverage == "complete":
        total = sum(parts)  # type: ignore[arg-type]
    return Usage(fresh_input=fresh, cache_read=cache_read, cache_write=cache_write, output=out,
                 total=total, source="log", coverage=coverage)
