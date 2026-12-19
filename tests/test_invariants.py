"""Fifth directive, section 7: independent information-preservation verification.

Each verifier reads the original and the candidate by its own route and compares structures, not substrings. The point
is that a defective transformation cannot certify itself: the diagnostic verifier re-parses the candidate's own bytes
through the canonical `[hbdiag]` parser, and the JSON verifier compares numeric and string lexemes as written.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import diagnostics as d  # noqa: E402
from hookbrake import invariants as inv  # noqa: E402

LOG = """=== test session starts ===
_________________________________ test_alpha __________________________________
>       assert compute(2) == 4
E       assert 3 == 4
tests/test_mod.py:12: AssertionError
_________________________________ test_beta ___________________________________
>       assert compute(3) == 9
E       assert 8 == 9
tests/test_mod.py:20: AssertionError
"""


def test_a_faithful_render_passes_the_diagnostic_invariants():
    rendered = d.render(LOG, d.parse(LOG))
    ok, reason, checks = inv.diagnostic_invariants(LOG, rendered)
    assert ok, reason
    assert {c.name for c in checks} == {"event-facts-present", "no-invented-facts", "order-representable"}


def test_a_dropped_event_fails_and_names_the_missing_fact():
    rendered = d.render(LOG, d.parse(LOG)).replace("test_beta", "test_other")
    ok, reason, _ = inv.diagnostic_invariants(LOG, rendered)
    assert not ok and "missing" in reason


def test_an_invented_event_fails_even_though_nothing_is_missing():
    rendered = d.render(LOG, d.parse(LOG)) + "\n[hbdiag] fail pytest id=ghost e=- a=- at=- | invented"
    ok, reason, _ = inv.diagnostic_invariants(LOG, rendered)
    assert not ok and "not in the original" in reason


def test_a_changed_expected_value_fails():
    rendered = d.render(LOG, d.parse(LOG)).replace("e=9", "e=10")
    ok, reason, _ = inv.diagnostic_invariants(LOG, rendered)
    assert not ok


def test_json_lexemes_are_compared_as_written():
    original = '{\n  "price": 1.5000,\n  "m": 0.12345678901234567890123456789,\n  "e": 1e-7\n}'
    good = '{"price":1.5000,"m":0.12345678901234567890123456789,"e":1e-7}'
    bad = '{"price":1.5,"m":0.12345678901234567890123456789,"e":1e-7}'
    assert inv.json_invariants(original, good)[0]
    ok, reason, _ = inv.json_invariants(original, bad)
    assert not ok and "numeric lexeme" in reason


def test_an_unknown_preservation_class_is_a_failed_verification_not_a_pass():
    ok, reason = inv.verify("something-new", "a", "b")
    assert not ok and "no verifier" in reason


def test_a_retrieved_slice_must_be_a_slice():
    original = "line one\nline two\nline three\n"
    assert inv.verify("retrieved-slice", original, "line two\n")[0]
    assert not inv.verify("retrieved-slice", original, "line four\n")[0]
