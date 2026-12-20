"""Savings ledger: what HookBrake trimmed, per day and per session, from its own local counters.

The per-day and per-session report shape (borrowed from ccusage, reimplemented on our own store) is the
evidence artifact for showing a company what the tool did on their machines. Every figure here is a local
estimate: characters saved are measured exactly, tokens are inferred from the local estimate (characters
divided by four, the same basis `hookbrake stats` uses), and a money figure appears only when the user
passes their own list price. Nothing is read from the network and nothing is presented as a provider bill.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from .state import StateStore

from .units import CHARS_PER_TOKEN  # one definition, in units.py
_INFERRED_NOTE = "characters / 4, a local estimate (not a provider tokenizer, not a bill)"


def _tokens(chars: int) -> int:
    return int(chars) // CHARS_PER_TOKEN


def _row_totals(row: Dict[str, Any]) -> Dict[str, Any]:
    trimmed = int(row.get("trimmed_chars") or 0)
    row["est_tokens_trimmed"] = _tokens(trimmed)
    return row


def build_ledger(
    store: Optional[StateStore], days: int = 7, price_per_mtok: Optional[float] = None
) -> Dict[str, Any]:
    """Per-day and per-session savings for the last `days` days, plus totals and an optional cost estimate.

    `store=None` (no state store yet) yields an empty report rather than an error.
    """
    since = time.time() - max(1, int(days)) * 86400
    if store is None:
        day_rows: List[Dict[str, Any]] = []
        session_rows: List[Dict[str, Any]] = []
    else:
        day_rows = [_row_totals(dict(r)) for r in store.metrics_by_day(since)]
        session_rows = [_row_totals(dict(r)) for r in store.metrics_by_session(since, limit=20)]

    counters = (
        "trimmed_chars",
        "est_tokens_trimmed",
        "compactions",
        "loops_blocked",
        "cap_blocks",
        "budget_blocks",
        "firewall_blocks",
        "secrets_redacted",
    )
    totals: Dict[str, Any] = {k: 0 for k in counters}
    for row in day_rows:
        for k in counters:
            totals[k] += int(row.get(k) or 0)
    totals["sessions"] = len(session_rows)

    estimate: Dict[str, Any] = {
        "inferred": True,
        "basis": _INFERRED_NOTE,
        "tokens_trimmed": totals["est_tokens_trimmed"],
        "price_per_mtok": price_per_mtok,
        "cost": None,
        "currency": "USD" if price_per_mtok is not None else None,
    }
    if price_per_mtok is not None:
        estimate["cost"] = round(totals["est_tokens_trimmed"] / 1_000_000.0 * float(price_per_mtok), 4)

    return {
        "window_days": max(1, int(days)),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "days": day_rows,
        "sessions": session_rows,
        "totals": totals,
        "estimate": estimate,
        "notes": [
            "Characters saved are measured by HookBrake itself; tokens are inferred, not counted by a provider.",
            "Only outputs HookBrake compacted or redacted appear here; a session with no rows saved nothing.",
        ],
    }


def format_ledger(report: Dict[str, Any]) -> str:
    """Plain-text table for a terminal."""
    lines: List[str] = []
    lines.append(f"HookBrake savings ledger - last {report['window_days']} day(s), local counters only")
    lines.append("")
    head = f"{'day':<12}{'trimmed chars':>15}{'est. tokens':>13}{'compactions':>13}{'loops':>7}{'caps':>6}{'budget':>8}{'firewall':>10}{'secrets':>9}"
    lines.append(head)
    if not report["days"]:
        lines.append("(no events recorded in this window)")
    for row in report["days"]:
        lines.append(
            f"{str(row.get('day', '')):<12}{int(row.get('trimmed_chars') or 0):>15,}"
            f"{int(row.get('est_tokens_trimmed') or 0):>13,}{int(row.get('compactions') or 0):>13,}"
            f"{int(row.get('loops_blocked') or 0):>7,}{int(row.get('cap_blocks') or 0):>6,}"
            f"{int(row.get('budget_blocks') or 0):>8,}{int(row.get('firewall_blocks') or 0):>10,}"
            f"{int(row.get('secrets_redacted') or 0):>9,}"
        )
    t = report["totals"]
    lines.append(
        f"{'total':<12}{t['trimmed_chars']:>15,}{t['est_tokens_trimmed']:>13,}{t['compactions']:>13,}"
        f"{t['loops_blocked']:>7,}{t['cap_blocks']:>6,}{t['budget_blocks']:>8,}{t['firewall_blocks']:>10,}"
        f"{t['secrets_redacted']:>9,}"
    )
    est = report["estimate"]
    if est["cost"] is not None:
        lines.append("")
        lines.append(
            f"Est. input-token saving at {est['price_per_mtok']} USD per million tokens: "
            f"{est['cost']} USD (inferred: {est['basis']})"
        )
    if report["sessions"]:
        lines.append("")
        lines.append("Top sessions by characters trimmed:")
        for row in report["sessions"][:10]:
            lines.append(
                f"  {str(row.get('session_id', ''))[:36]:<38}{int(row.get('trimmed_chars') or 0):>12,} chars"
                f"{int(row.get('est_tokens_trimmed') or 0):>12,} est. tokens"
            )
    lines.append("")
    for note in report["notes"]:
        lines.append(f"  note: {note}")
    return "\n".join(lines)
