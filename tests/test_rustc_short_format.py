"""The rustc round: its compiler-location claim was unevidenced, and its short format extracted nothing at all.

`cargo build --message-format short` prints `path:line:col: error[E0308]: message`. The parser matched neither that shape
nor anything else on such a line, so a CI log in short format produced zero events. The audit is what made this visible:
the parser claimed compiler-location while its own sample carried none.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import completeness as cp  # noqa: E402
from hookbrake import diagnostics as diag  # noqa: E402
from hookbrake.parsers import parse  # noqa: E402

SHORT = ("src/main.rs:4:9: error[E0308]: mismatched types\n"
         "src/main.rs:12:1: warning: unused import `std::io`\n"
         "error: aborting due to 1 previous error\n")


def test_short_format_lines_are_extracted_with_their_code_severity_and_location():
    events = parse(SHORT).events
    assert len(events) == 3, [e.kind for e in events]
    first = events[0]
    assert (first.kind, first.code, first.status) == ("compile_error", "E0308", "error")
    assert (first.location.path, first.location.line, first.location.column) == ("src/main.rs", 4, 9)
    assert events[1].kind == "warning" and events[1].status == "warn"


def test_the_arrow_span_the_full_format_prints_is_a_shape_the_gate_can_see():
    """The parser claimed compiler-location while printing `--> path:line:col`; the gate now has that shape too, so the
    claim is checkable rather than assumed."""
    assert cp.CLASS_ARROW_SPAN in {name for name, _ in cp.SHAPES}
    inv = cp.inventory("error[E0308]: mismatched types\n  --> src/ledger.rs:42:9\n")
    assert inv.by_class.get(cp.CLASS_ARROW_SPAN) == 1


def test_a_short_format_render_is_complete():
    payload = [p for n, p in diag.candidates(SHORT) if n == "diagnostics-events"][0]
    verdict = cp.assess(SHORT, payload)
    assert verdict.status == cp.COMPLETE, verdict.render()


def test_the_rustc_contract_claims_only_classes_the_gate_can_verify():
    assert set(cp.CONTRACTS["rustc"]) <= {name for name, _ in cp.SHAPES}
