"""The independent completeness gate: it must not share the parser's blind spot, and it must default to declining.

The last two rows are the ones that matter most: a payload the gate cannot assess resolves to `unknown`, and `unknown`
does not permit an optimization. That is the posture change the supervisor asked for.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import completeness as cp  # noqa: E402

GO_FILE = ROOT / "tests" / "fixtures" / "holdout5" / "go_test_failures.txt"
GO_PAYLOAD = """[hookbrake diagnostics] 2 events (2 fail)
[hbdiag] fail go-test id=TestWindow e=- a=- at=window_test.go:42 | got 41, want 42
FAILED TestWindow
FAILED TestBudget
"""


def test_the_gate_counts_shapes_from_the_raw_text_not_from_the_parser():
    inv = cp.inventory(GO_FILE.read_text(encoding="utf-8"))
    # 45 Go build diagnostics plus the two test-failure detail lines, which carry the same shape and are equally real.
    assert inv.by_class[cp.CLASS_COMPILER_LOCATION] == 47, inv.by_class
    assert sum(1 for line in inv.lines[cp.CLASS_COMPILER_LOCATION] if "unused variable" in line) == 45
    assert inv.by_class[cp.CLASS_TEST_FAILURE] >= 2


def test_the_cohort5_payload_is_incomplete_and_the_native_output_stands():
    verdict = cp.assess(GO_FILE.read_text(encoding="utf-8"), GO_PAYLOAD, parser="go")
    assert verdict.status == cp.INCOMPLETE
    assert verdict.allows_optimization is False
    assert "45" in verdict.reason or "diagnostic line" in verdict.reason


def test_a_payload_that_states_how_many_it_left_out_is_complete():
    original = GO_FILE.read_text(encoding="utf-8")
    payload = GO_PAYLOAD + "\n[hookbrake: 47 diagnostic facts left out of this view; all recoverable]\n"
    verdict = cp.assess(original, payload)
    assert verdict.status == cp.COMPLETE and verdict.allows_optimization is True


def test_a_stated_count_that_does_not_cover_the_loss_does_not_pass():
    original = GO_FILE.read_text(encoding="utf-8")
    payload = GO_PAYLOAD + "\n[hookbrake: 3 diagnostic facts left out of this view]\n"
    assert cp.assess(original, payload).status == cp.INCOMPLETE


def test_a_payload_that_carries_every_line_is_complete():
    original = "\n".join(["src/a.rs:1:1: error: bad", "src/b.rs:2:2: error: worse"]) + "\n"
    assert cp.assess(original, original).status == cp.COMPLETE


def test_mixed_classes_are_all_defended():
    original = (
        "Traceback (most recent call last):\n  File \"x.py\", line 3, in f\nValueError: nope\n"
        "src/a.ts(12,5): error TS2322: bad type\n"
        "FAILED tests/test_x.py::test_a - assert 1 == 2\n"
        "error[E0308]: mismatched types\n"
    )
    classes = cp.inventory(original).classes()
    assert cp.CLASS_TRACEBACK in classes and cp.CLASS_TSC_PAREN in classes
    assert cp.CLASS_TEST_FAILURE in classes and cp.CLASS_ERROR_CODE in classes
    assert cp.assess(original, "a summary that carries none of them\n").status == cp.INCOMPLETE


def test_an_unrecognised_non_trivial_payload_is_unknown_not_complete():
    original = "STAGE 7: something went sideways in a format nobody has seen before\n" * 20
    verdict = cp.assess(original, "STAGE 7: sideways\n")
    assert verdict.status == cp.UNKNOWN and verdict.allows_optimization is False
    assert "cannot be established" in verdict.reason


def test_a_trivial_payload_with_no_shapes_is_nothing_at_stake():
    assert cp.assess("ok\n", "ok\n").status == cp.COMPLETE


def test_a_multiline_error_is_counted_once_per_diagnostic_line():
    original = (
        "src/a.c:10:5: error: expected ';'\n"
        "    int x = 1\n"
        "    ^\n"
        "src/a.c:20:5: error: another\n"
    )
    inv = cp.inventory(original)
    assert inv.by_class[cp.CLASS_COMPILER_LOCATION] == 2, "the caret and the source line are not separate diagnostics"


def test_the_audit_reports_unverifiable_claims_and_unclaimed_classes():
    rows = {r["parser"]: r for r in cp.audit({"go-test": GO_FILE.read_text(encoding="utf-8")})}
    assert rows["go-test"]["claims"] and rows["go-test"]["gate_can_see"]
    assert all(isinstance(r["unverifiable_claims"], tuple) for r in rows.values())


def test_the_gate_is_wired_into_the_candidate_offering_not_only_available(tmp_path):
    """A gate nothing consults is a document. Two cases, both about content rather than wiring.

    1. The payload cohort 5 actually shipped - a render with no build diagnostics and no omission statement - is still
       refused, by content.
    2. The same Go file rendered by the fixed parser is *complete*: all 50 diagnostic-shaped lines accounted for, 45 of
       them build diagnostics. It is then declined because the render is larger than the original, which is the size
       rule doing its job on a file that is 45 dense errors and nothing else. Pass-through there is a size decision, not
       an ignorance one, and the difference is the whole point of the gate.
    """
    from hookbrake import candidate as cand
    from hookbrake import compactor

    original = GO_FILE.read_text(encoding="utf-8")
    assert cp.assess(original, GO_PAYLOAD).status == cp.INCOMPLETE
    assert cp.assess(original, GO_PAYLOAD).missing, "the cohort 5 payload must still be short of the build diagnostics"

    verdict = cp.assess(original, GO_PAYLOAD)
    assert "not in the payload" in verdict.reason
    missing_count = int(verdict.reason.split()[0])
    assert missing_count >= 45, f"the 45 build diagnostics are the point, and {missing_count} lines are unaccounted"

    comp = compactor.compact_output(original, threshold_chars=200, artifacts_dir=tmp_path, min_input_chars=1,
                                    pointer_mode="handle")
    items = cand.diagnostics_candidates(original, artifact_path=str(comp.artifact_path), handle=comp.handle)
    for item in items:
        assert cp.assess(original, item.payload).status == cp.COMPLETE
        assert len(item.payload) < len(original), "an offered render must be smaller than what it replaces"
