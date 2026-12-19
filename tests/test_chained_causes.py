"""Item 5: causes, verified rather than assumed.

Two exceptions in one log are not two unrelated failures when the original says one was raised while handling the
other. The parser records the chain marker, the render carries it verbatim, and the gate accounts a traceback header by
the exception it introduces rather than by whether a render echoed the boilerplate.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import completeness as cp  # noqa: E402
from hookbrake import diagnostics as diag  # noqa: E402
from hookbrake.parsers import parse  # noqa: E402

CHAIN = ROOT / "tests" / "fixtures" / "mixed" / "chained_traceback.txt"


def _text() -> str:
    return CHAIN.read_text(encoding='utf-8')


def test_the_chain_marker_is_recorded_on_the_exception_it_introduces():
    events = parse(_text()).events
    assert [e.identity for e in events] == ["ValueError", "RuntimeError"]
    assert events[0].cause == "", "the inner exception was not caused by anything above it"
    assert "direct cause" in events[1].cause, events[1].cause


def test_the_render_carries_the_cause_verbatim_so_the_direction_is_the_original_s_own():
    payload = [p for n, p in diag.candidates(_text()) if n == "diagnostics-events"][0]
    assert "cause: The above exception was the direct cause of the following exception" in payload


def test_a_traceback_header_is_accounted_for_by_the_exception_it_introduces():
    payload = [p for n, p in diag.candidates(_text()) if n == "diagnostics-events"][0]
    verdict = cp.assess(_text(), payload)
    assert verdict.status == cp.COMPLETE, verdict.render()


def test_a_render_that_drops_the_outer_exception_is_refused():
    """The whole point of the chain: losing the outer exception loses why the task actually failed."""
    payload = "[hookbrake diagnostics] 1 events (1 error)\n[hbdiag] error python id=ValueError at=app/ledger.py:42 | no rows"
    verdict = cp.assess(_text(), payload)
    assert verdict.status == cp.INCOMPLETE


def test_chained_tracebacks_compress():
    payload = [p for n, p in diag.candidates(_text()) if n == "diagnostics-events"][0]
    assert len(payload) < len(_text()), "before this change every traceback render was refused as incomplete"


def test_a_traceback_header_with_no_exception_line_is_still_a_missing_line():
    """A truncated traceback is not accounted for by an exception that never appears in it."""
    text = _text() + "\nTraceback (most recent call last):\n"
    verdict = cp.assess(text, "ValueError: no rows\nRuntimeError: report generation failed\n")
    assert verdict.status == cp.INCOMPLETE


def test_an_arm_does_not_leave_its_switch_set_for_the_next_caller():
    """The gate found this by running the whole suite in one process.

    `harness.apply_arm_flags` set `diagnostics.TEMPLATES_ENABLED` and never put it back, so after any test that ran an
    arm with templates off, every later render in that process used the summary renderer and lost its cause line.
    """
    from hookbrake import diagnostics, harness

    before = diagnostics.TEMPLATES_ENABLED
    try:
        harness.apply_arm_flags("hookbrake")  # wrapped, and its features do not include templates
        assert diagnostics.TEMPLATES_ENABLED is False
    finally:
        diagnostics.TEMPLATES_ENABLED = before
    # run_arm restores on the way out, including when the run raises
    previous = harness.apply_arm_flags("hookbrake")
    harness.restore_arm_flags(previous)
    assert diagnostics.TEMPLATES_ENABLED is before
