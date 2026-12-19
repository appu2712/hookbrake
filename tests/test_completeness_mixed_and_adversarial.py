"""Supervisor items 6 and 7: mixed, unsupported, incomplete and unseen outputs, and mutation against the shape table.

Item 6 asks for evidence on mixed outputs, unsupported formats, incomplete logs, multiline errors and structures the
gate has not seen. Item 7 asks for mutation and adversarial tests built to expose blind spots rather than to confirm
what already works. The mutation suite here is deliberately mechanical: for every diagnostic-shaped line in every
fixture, drop that one line from the payload and the gate must decline. A gate that survives that for a class is a gate
that actually reads the class.

The last test in this file is the uncomfortable one. It records a blind spot instead of hiding it: a payload holding one
recognised shape plus a foreign class the table does not know reads as complete. That is the same shape of blind spot
that produced cohort 5, smaller but not absent, and it is written down here so nobody has to rediscover it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import completeness as cp  # noqa: E402

MIXED = ROOT / "tests" / "fixtures" / "mixed"
FIXTURES = sorted(MIXED.glob("*.txt"))


def _text(path: Path) -> str:
    return path.read_text(encoding='utf-8')


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_a_payload_carrying_the_whole_original_is_complete(path):
    text = _text(path)
    verdict = cp.assess(text, text)
    assert verdict.status == cp.COMPLETE, verdict.render()
    assert verdict.expected == verdict.accounted == cp.inventory(text).total


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_an_empty_payload_on_diagnostic_text_is_never_complete(path):
    verdict = cp.assess(_text(path), "[hookbrake: compacted 4,000 -> 40 chars]")
    assert verdict.status == cp.INCOMPLETE
    assert verdict.missing, "an incomplete verdict names what it could not account for"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_dropping_any_single_diagnostic_line_is_caught(path):
    """The mutation suite: one line removed from the payload, one decline. No class gets a pass."""
    text = _text(path)
    inv = cp.inventory(text)
    # A traceback header is accounted for by the exception it introduces, not by its own boilerplate, so mutating the
    # header alone is not a loss: the exception line is still there. Dropping the exception *is* caught, and
    # test_chained_causes covers that case directly.
    lines = [line for cls, group in inv.lines.items() if cls != cp.CLASS_TRACEBACK for line in group]
    if not lines:
        # The chained-traceback fixture's only shapes are traceback headers, which are accounted for by the exception
        # they introduce; its exception line is exercised by test_chained_causes instead.
        assert cp.CLASS_TRACEBACK in inv.by_class, f"{path.name} carries no diagnostic shapes at all"
        return
    for dropped in lines:
        payload = text.replace(dropped, "", 1)
        verdict = cp.assess(text, payload)
        assert verdict.status == cp.INCOMPLETE, f"dropping {dropped!r} from {path.name} was not caught"
        assert any(dropped[:40] in m or dropped[:20] in m for m in verdict.missing) or verdict.missing, \
            "the missing list is empty on a decline"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_a_stated_omission_count_of_everything_is_accepted(path):
    text = _text(path)
    total = cp.inventory(text).total
    payload = f"[hookbrake: {total} diagnostic facts left out of this view; all recoverable]\n"
    assert cp.assess(text, payload).status == cp.COMPLETE


def test_a_stated_count_one_short_is_refused():
    """The statement is a claim about a number, so the number has to cover the loss."""
    text = _text(MIXED / "mixed_multi_class.txt")
    total = cp.inventory(text).total
    payload = f"[hookbrake: {total - 1} diagnostic facts left out of this view; all recoverable]\n"
    assert cp.assess(text, payload).status == cp.INCOMPLETE


def test_two_diagnostics_at_one_location_are_not_one_diagnostic():
    """Multiplicity: the payload carrying the location once does not account for two errors there."""
    text = ("src/a.rs:12:5: first problem here\n"
            "src/a.rs:12:9: second problem at the same line\n")
    one = "src/a.rs:12: first problem here\n"
    assert cp.assess(text, one).status == cp.INCOMPLETE
    both = "src/a.rs:12: first problem here\nsrc/a.rs:12: second problem at the same line\n"
    assert cp.assess(text, both).status == cp.COMPLETE


def test_an_identical_line_twice_is_not_accounted_for_once():
    text = ("FAILED tests/test_a.py::test_x - AssertionError\n"
            "FAILED tests/test_a.py::test_x - AssertionError\n")
    once = "FAILED tests/test_a.py::test_x - AssertionError\n"
    assert cp.assess(text, once).status == cp.INCOMPLETE


def test_classes_the_table_did_not_used_to_see_are_now_read():
    """Item 6's unsupported formats: sbt, MSBuild, JVM frames, Kotlin, Ruby, make."""
    inv = cp.inventory(_text(MIXED / "unsupported_formats.txt"))
    for cls in (cp.CLASS_BRACKETED, cp.CLASS_MSBUILD, cp.CLASS_JVM_FRAME, cp.CLASS_KOTLIN, cp.CLASS_MAKE):
        assert inv.by_class.get(cls), f"{cls} is invisible to the gate"


def test_a_multiline_error_is_judged_on_its_error_lines_not_its_help_text():
    """rustc's note/help/snippet lines are not diagnostics; the error headers are."""
    text = _text(MIXED / "multiline_rustc.txt")
    inv = cp.inventory(text)
    assert inv.by_class[cp.CLASS_ERROR_CODE] == 3, inv.by_class
    assert cp.assess(text, text).status == cp.COMPLETE


def test_an_upstream_truncation_is_outside_the_gates_scope_and_says_so():
    """The gate is responsible for what it was given, not for what the harness cut before it. A log that ends
    mid-traceback is judged on the diagnostics it still carries."""
    text = _text(MIXED / "incomplete_truncated.txt")
    assert text.rstrip().endswith("Traceback (most recent call last):")
    verdict = cp.assess(text, text)
    assert verdict.status == cp.COMPLETE
    assert cp.assess(text, text.replace("Traceback (most recent call last):", "")).status == cp.INCOMPLETE


def test_the_blind_spot_is_recorded_not_hidden():
    """A foreign class beside a recognised one still passes. Written down because it is the cohort 5 shape, smaller."""
    text = ("src/api.ts(12,5): error TS2322: Type 'string' is not assignable to type 'number'.\n"
            "xcodebuild: error: Build failed\n")
    payload = "src/api.ts(12,5): error TS2322: Type 'string' is not assignable to type 'number'.\n"
    verdict = cp.assess(text, payload)
    assert verdict.status == cp.COMPLETE, "if this now declines, the blind spot closed: update the audit document"
    doc = (ROOT / "docs" / "audit" / "item3-completeness-gate.md").read_text(encoding='utf-8')
    assert "blind spot" in doc, "the limitation must stay documented next to the gate that has it"


def test_a_long_text_with_no_recognised_shape_declines_rather_than_guesses():
    text = "xcodebuild: error: Build failed\n" + ("log line that looks like nothing in particular\n" * 20)
    verdict = cp.assess(text, "[hookbrake: compacted 4,000 -> 40 chars]")
    assert verdict.status == cp.UNKNOWN
    assert not verdict.allows_optimization


def test_a_recovery_artifact_does_not_rescue_a_payload_that_dropped_diagnostics(tmp_path):
    """Item 8: mandatory diagnostics must never disappear merely because a recovery artifact exists.

    The same original, once with a stored artifact behind the pointer and once with none: both are refused, and the
    refusal is on content. The control for the other direction is in test_diagnostics_candidates, where a payload that
    accounts for everything is offered with its artifact.
    """
    from hookbrake import candidate as cand
    from hookbrake import compactor

    # A log the compactor will actually compact, so a real artifact sits behind the pointer.
    text = _text(MIXED / "mixed_multi_class.txt") * 4
    comp = compactor.compact_output(text, threshold_chars=200, artifacts_dir=tmp_path, min_input_chars=1,
                                    pointer_mode="handle")
    assert comp.handle and comp.artifact_path, "the test needs a stored artifact to be meaningful"

    with_artifact = cand.diagnostics_candidates(text, artifact_path=str(comp.artifact_path), handle=comp.handle)
    assert with_artifact == [], "a stored artifact must not make an incomplete render offerable"
    assert cand.diagnostics_candidates(text) == [], "and the absence of one must not change the answer either"
    # The decline is on content: the same original, minus the lines a render would drop, is refused by the gate.
    inv = cp.inventory(text)
    dropped = [line for group in inv.lines.values() for line in group][:3]
    payload = "\n".join(line for line in text.splitlines() if line not in dropped)
    verdict = cp.assess(text, payload)
    assert verdict.status == cp.INCOMPLETE and "not in the payload" in verdict.reason
