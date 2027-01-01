"""Fourth directive, section 6: structured diagnostic extraction.

The property under test is not "the output got smaller". It is that the rendered form keeps every fact an agent acts on
(identity, expected, actual, location, cause, phase) while removing the noise around it, that aggregation is exact
rather than approximate, and that an unknown format produces nothing at all so the native output survives.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import candidate as cand  # noqa: E402
from hookbrake import diagnostics as d  # noqa: E402
from hookbrake.shapes import compact_diagnostics  # noqa: E402

PYTEST_LOG = """=== test session starts ===
tests/test_mod.py::test_alpha FAILED
=================================== FAILURES ===================================
_________________________________ test_alpha __________________________________
    def test_alpha():
>       assert compute(2) == 4
E       assert 3 == 4
tests/test_mod.py:12: AssertionError
=========================== short test summary info ============================
FAILED tests/test_mod.py::test_alpha - AssertionError: assert 3 == 4
FAILED tests/test_mod.py::test_gamma - AssertionError: boom
= 2 failed in 0.40s =
"""

GCC = """src/a.c:12:5: error: use of undeclared identifier 'x'
src/b.c:3:1: warning: unused variable 'y'
src/a.c:40:2: error: expected ';' before '}'
"""

TSC = "src/app.ts(10,5): error TS2322: Type 'string' is not assignable to type 'number'.\n"

JEST = """\u25cf math \u203a adds
  Expected: 4
  Received: 3
  at Object.<anonymous> (src/a.test.js:10:5)
\u25cf math \u203a subtracts
  Expected: 1
  Received: 2
  at Object.<anonymous> (src/a.test.js:18:5)
"""

GO = """--- FAIL: TestAdd (0.00s)
    add_test.go:12: got 3, want 4
--- FAIL: TestSub (0.00s)
    sub_test.go:8: got 2, want 1
"""

RUST = """error[E0308]: mismatched types
 --> src/main.rs:3:5
error: aborting due to previous error
"""


def test_pytest_events_carry_identity_expected_actual_and_location():
    events = d.parse(PYTEST_LOG)
    assert events and len(events) == 2
    alpha = events[0]
    assert alpha.identity == "test_alpha" and alpha.status == d.FAIL and alpha.phase == "test"
    assert (alpha.expected, alpha.actual) == ("4", "3")
    assert (alpha.location.path, alpha.location.line) == ("tests/test_mod.py", 12)


def test_pytest_does_not_report_the_same_failure_twice():
    """The block and the short-summary line describe one failure; the richer record wins."""
    events = d.parse(PYTEST_LOG)
    identities = [e.identity for e in events]
    assert len(identities) == len(set(identities))
    assert sum(1 for e in events if e.identity.endswith("test_alpha")) == 1


def test_compiler_events_carry_severity_and_position():
    events = d.parse(GCC)
    assert [e.status for e in events] == [d.ERROR, d.WARN, d.ERROR]
    assert events[0].location.render() == "src/a.c:12:5"
    assert events[0].phase == "build"


def test_typescript_events_keep_the_error_code():
    events = d.parse(TSC)
    assert events[0].identity == "TS2322"
    assert events[0].location.render() == "src/app.ts:10:5"


def test_jest_events_carry_expected_and_actual():
    events = d.parse(JEST)
    assert len(events) == 2
    assert (events[0].expected, events[0].actual) == ("4", "3")
    assert events[0].location.render() == "src/a.test.js:10:5"


def test_go_events_keep_the_test_name_and_location():
    events = d.parse(GO)
    assert [e.identity for e in events] == ["TestAdd", "TestSub"]
    assert events[0].location.render() == "add_test.go:12"


def test_rust_events_keep_the_error_code():
    events = d.parse(RUST)
    assert events[0].identity == "E0308" and events[0].location.line == 3


def test_an_unknown_format_produces_nothing():
    prose = "this is just prose about a build that went fine, nothing diagnostic here at all\n" * 3
    assert d.parse(prose) is None
    assert compact_diagnostics(prose) is None
    assert d.candidates(prose) == []


def test_exact_duplicate_aggregation_counts_without_merging_different_events():
    a = d.DiagnosticEvent("compiler", "build", "", d.ERROR, "same message")
    b = d.DiagnosticEvent("compiler", "build", "", d.ERROR, "same message")
    c = d.DiagnosticEvent("compiler", "build", "", d.ERROR, "other message")
    agg = d.aggregate([a, b, c])
    assert [(e.message, n) for e, n in agg] == [("same message", 2), ("other message", 1)]


def test_progress_lines_are_aggregated_not_dropped():
    text = "\n".join(["[ 10%] Building foo", "[ 40%] Building bar", "[ 90%] Building baz"] * 40)
    count, first, last = d.progress_summary(text)
    assert count == 120 and "10%" in first and "90%" in last


def test_template_factoring_is_lossless():
    """Messages that differ only in an identifier become one line, and every identifier is still there."""
    events = [d.DiagnosticEvent("compiler", "build", "", d.ERROR, "undefined symbol s%d" % i) for i in range(5)]
    lines = d.factor_templates(events)
    joined = "\n".join(lines)
    assert "undefined symbol s{n}" in joined
    # Lossless means reconstructable: the template plus the listed fragments reproduces every original message.
    template, _, rest = joined.partition(" :: ")
    fragments = [f.strip() for f in rest.split(",")]
    assert [template.split("share: ")[1].replace("{n}", f) for f in fragments] == [e.message for e in events]


def test_the_render_is_smaller_and_keeps_every_fact():
    rendered = d.render(PYTEST_LOG, d.parse(PYTEST_LOG))
    assert len(rendered) < len(PYTEST_LOG)
    ok, note = d.facts_preserved(PYTEST_LOG, rendered)
    assert ok, note
    for fact in ("test_alpha", "test_gamma", "e=4", "a=3", "tests/test_mod.py:12"):
        assert fact in rendered


def test_verification_fails_when_a_fact_is_dropped():
    rendered = d.render(PYTEST_LOG, d.parse(PYTEST_LOG)).replace("test_gamma", "test_other")
    ok, note = d.facts_preserved(PYTEST_LOG, rendered)
    # The verdict is what this test is about; the note may say "missing" (the parse comparison) or "absent" (the text
    # coverage check that now runs first). Either way it must be a refusal, and it must not claim the facts survived.
    assert not ok and ("missing" in note or "absent" in note), note


def test_the_controller_admits_the_candidate_on_the_complete_payload():
    shape = compact_diagnostics(PYTEST_LOG)
    assert shape is not None and len(shape) < len(PYTEST_LOG)
    sel = cand.select(PYTEST_LOG, [cand.Candidate("diagnostics", shape, len(shape), cand.DIAGNOSTIC)],
                      same_class_ok=True)
    assert sel.name == "diagnostics"
    assert sel.record["preservation"] == "diagnostic-facts"


def test_a_candidate_that_drops_a_fact_is_rejected_by_verification():
    shape = compact_diagnostics(PYTEST_LOG).replace("test_gamma", "test_other")
    sel = cand.select(PYTEST_LOG, [cand.Candidate("diagnostics", shape, len(shape), cand.DIAGNOSTIC)],
                      same_class_ok=True)
    assert sel.name == "baseline"
    assert sel.rejected[0]["admission_basis"] == "verification-failed"


# ------------------------------------------------------------------ through the compactor

def _realistic_log(failures: int = 60) -> str:
    body = ["=== test session starts ===", "collected %d items" % failures]
    for i in range(failures):
        body += [
            "",
            "_________________________________ test_case_%d __________________________________" % i,
            "",
            "    def test_case_%d():" % i,
            ">       assert compute(%d) == %d" % (i, i + 1),
            "E       assert %d == %d" % (i, i + 1),
            "tests/test_mod.py:%d: AssertionError" % (10 + i),
        ]
    body.append("= %d failed in 3.0s =" % failures)
    return "\n".join(body) + "\n"


def _padded(log: str) -> str:
    """The realistic log with passing output in front of its failures.

    A log of 12,131 characters with 60 failures cannot be digested at all: identity alone - every failure's id and first
    error line - is about two thirds of it, so no shape reaches the worth-it gate (at most half the file) and the
    correct answer is a pass-through. That made this test assert a shape the rules would never emit. The real shape is a
    large log with its failures spread through it, so the fixture is padded to that shape rather than the assertion
    being loosened.
    """
    target = max(120_000, 10 * len(log))
    filler = "\n".join(f"tests/test_ok_{i}.py PASSED [{i % 100}%]" for i in range((target - len(log)) // 32 + 1))
    head, sep, tail = log.partition("=== test session starts ===")
    return head + sep + "\n" + filler + tail if sep else log + "\n" + filler


def test_the_compactor_picks_the_diagnostics_shape_for_a_test_log(tmp_path):
    from hookbrake.compactor import compact_output

    log = _padded(_realistic_log())
    res = compact_output(log, threshold_chars=2000, artifacts_dir=tmp_path, shapes=True)
    assert "diagnostics" in res.strategy, res.strategy
    assert res.final_chars < res.original_chars
    for i in (0, 17, 59):
        assert "test_case_%d" % i in res.text, "a failure identity was dropped"
    ok, note = d.facts_preserved(log, res.text)
    assert ok, note


# ------------------------------------------------------------------ section 6: structural grouping

def _grouped_log(n: int = 4) -> str:
    body = ["=== test session starts ==="]
    for i in range(n):
        body += [
            "_________________________________ test_case_%d __________________________________" % i,
            ">       assert compute(%d) == %d" % (i, i + 1),
            "E       assert %d == %d" % (i, i + 1),
            "tests/test_mod.py:%d: AssertionError" % (10 + i),
        ]
    return "\n".join(body) + "\n"


def test_grouping_is_structural_and_keeps_every_variable():
    log = _grouped_log()
    events = d.parse(log)
    groups = d.group_events(events)
    assert len(groups) == 1 and len(groups[0].members) == 4
    rendered = d.candidate_templates(log, events)[1]
    assert "share=" in rendered
    for i in range(4):
        assert "test_case_%d e=%d a=%d" % (i, i + 1, i) in rendered


def test_reconstruction_reproduces_the_event_sequence_in_order():
    log = _grouped_log(5)
    events = d.parse(log)
    groups = d.group_events(events)
    ok, note = d.verify_reconstruction(groups, events)
    assert ok, note
    assert [e.identity for e in d.reconstruct(groups)] == [e.identity for e in events]


def test_events_that_differ_structurally_are_never_grouped():
    """Different status, code or location shape means different events, whatever the message looks like."""
    a = d.DiagnosticEvent("compiler", "build", "", d.ERROR, "undefined symbol 1", location=d.Location("a.c", 1))
    b = d.DiagnosticEvent("compiler", "build", "", d.WARN, "undefined symbol 2", location=d.Location("a.c", 2))
    c = d.DiagnosticEvent("compiler", "build", "E1", d.ERROR, "undefined symbol 3", location=d.Location("b.c", 1))
    groups = d.group_events([a, b, c])
    assert all(len(g.members) == 1 for g in groups)


def test_grouping_is_rejected_when_variables_cannot_be_extracted():
    """A group whose variables cannot be extracted is refused, and per-event lines are used instead."""
    a = d.DiagnosticEvent("compiler", "build", "", d.ERROR, "value 1 is odd")
    b = d.DiagnosticEvent("compiler", "build", "", d.ERROR, "value 2 is even")
    groups = d.group_events([a, b])
    for group in groups:  # force the unreliable state the guard exists for
        group.reliable = False
        group.reason = "variables not extractable for test"
    ok, note = d.verify_reconstruction(groups, [a, b])
    assert not ok and "not extractable" in note
    lines = d.factor_templates([a, b])
    assert any("value 1 is odd" in line for line in lines)
    assert any("value 2 is even" in line for line in lines)


def test_all_candidates_include_the_native_baseline():
    log = _grouped_log()
    names = [n for n, _t in d.candidates(log)]
    assert names[0] == "native"
    # Two mechanisms, not five: the four renderers this used to return had byte-identical bodies and differed only in
    # a header line, so they are one candidate named for what it does (see diagnostics.candidates).
    assert {"native", "diagnostics-indexed", "diagnostics-events"} <= set(names)


def test_every_replacing_candidate_preserves_the_facts():
    """Every candidate except the index view, which points at detail it does not carry by design."""
    log = _grouped_log(6)
    for name, text in d.candidates(log):
        if name == "diagnostics-indexed":
            continue
        ok, note = d.facts_preserved(log, text)
        assert ok, f"{name}: {note}"


def test_the_index_view_is_deliberately_not_fact_complete():
    """The index carries identities and places only, so it may not replace the output on its own."""
    log = _grouped_log(6)
    indexed = dict(d.candidates(log))["diagnostics-indexed"]
    ok, note = d.facts_preserved(log, indexed)
    # Since P05 the index is refused for a stated reason rather than a parse failure: it carries no artifact, so the
    # detail behind its references cannot be retrieved.
    assert not ok and ("artifact" in note or "could not be re-parsed" in note), note


def test_multiplicity_survives_duplicate_aggregation():
    log = _grouped_log(3)
    text = d.candidate_duplicates(log, d.parse(log))[1]
    assert "3 events" in text
