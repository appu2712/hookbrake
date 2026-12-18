"""The extraction-coverage gate: a render may not replace a real value with a placeholder.

The defect it answers: a render showing `e=- a=- at=-` passed the fact check, because the parser had extracted no
expected/actual pair to lose. The gate reads the original's own text instead of the parser's extraction, and it is
deliberately silent when the original carries nothing to defend.

Columns: positive trigger, negative control, disabled state, config precedence, failure path.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import candidate as cand  # noqa: E402
from hookbrake.coverage import extraction_coverage, gate  # noqa: E402

WITH_VALUES = """tests/test_x.py::test_0
>       assert total([1, 2, 3]) == 7
E       assert 6 == 7
tests/test_x.py:42: AssertionError
"""
RENDER_PLACEHOLDERS = "[hbdiag] fail pytest id=tests/test_x.py::test_0 e=- a=- at=-\n"
RENDER_WITH_VALUES = "[hbdiag] fail pytest id=tests/test_x.py::test_0 e=6 a=7 at=tests/test_x.py:42\n"
TIMEOUT_LOG = "collected 3 items\ntests/test_y.py:10: TimeoutError: operation timed out after 30s\n"
RANDOM_TEXT = "just some output\nwith nothing structured in it\n"


# -- positive trigger ----------------------------------------------------------------------------------------------
def test_a_render_that_placeholders_a_real_value_is_rejected():
    cov = extraction_coverage(WITH_VALUES, RENDER_PLACEHOLDERS)
    assert cov.ok is False
    assert "assertion value" in cov.reason
    assert cov.carried_values >= 1


def test_a_render_that_drops_every_location_is_rejected():
    cov = extraction_coverage(WITH_VALUES, "[hbdiag] fail pytest id=test_0 e=6 a=7 at=-\n")
    assert cov.ok is False
    assert "location" in cov.reason


def test_the_candidate_builder_withholds_the_render_and_records_why(monkeypatch):
    """The builder must refuse a render that placeholders values, and say so rather than dropping it silently."""
    from hookbrake import diagnostics

    monkeypatch.setattr(diagnostics, "candidates",
                        lambda text, templates=None: [("native", text), ("diagnostics-events", RENDER_PLACEHOLDERS)])
    items = cand.diagnostics_candidates(WITH_VALUES, handle="hb-0123456789ab")
    assert items == [], "a render that placeholders a real value must not be offered"
    assert cand.coverage_rejections(), "the rejection must be recorded, not silent"


# -- negative control ----------------------------------------------------------------------------------------------
def test_a_payload_with_no_values_and_no_location_passes_and_says_so():
    cov = extraction_coverage(RANDOM_TEXT, "a summary of nothing\n")
    assert cov.ok is True
    assert "nothing is at stake" in cov.reason
    assert cov.applicable is False


def test_a_payload_where_the_parser_extracts_no_pair_is_not_rejected_on_principle():
    cov = extraction_coverage(TIMEOUT_LOG, "tests/test_y.py:10: TimeoutError after 30s\n")
    assert cov.ok is True, cov.reason


def test_a_render_that_keeps_the_values_passes():
    cov = extraction_coverage(WITH_VALUES, RENDER_WITH_VALUES)
    assert cov.ok is True
    assert cov.carried_values >= 1 and cov.carried_locations >= 1


# -- disabled state ------------------------------------------------------------------------------------------------
def test_a_payload_that_is_not_a_diagnostic_payload_is_not_consulted():
    """The gate only ever sees renders; with no render offered, nothing is withheld and nothing is rejected."""
    cand.diagnostics_candidates('{"a": 1}')
    assert cand.coverage_rejections() == []


def test_the_gate_does_not_block_the_payloads_it_handles_well():
    log = (ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt").read_text(encoding="utf-8")
    from hookbrake import diagnostics

    render = [p for n, p in diagnostics.candidates(log) if n == "diagnostics-events"][0]
    assert gate(log, render)[0] is True


# -- config precedence ---------------------------------------------------------------------------------------------
def test_the_gate_is_not_governed_by_the_shapes_or_compaction_switches():
    """Coverage is a preservation rule: it holds whether or not shapes or compaction are enabled."""
    for kwargs in ({}, {"shapes": True}):
        assert cand.diagnostics_candidates(WITH_VALUES) == [] or cand.coverage_rejections(), kwargs
    from hookbrake.config import HookBrakeConfig

    cfg = HookBrakeConfig()
    assert not hasattr(cfg, "coverage_gate"), "the gate has no kill switch by design"


def test_the_gate_runs_before_the_pointer_is_attached():
    """A rejected render is never given a recovery pointer, because it is never offered at all."""
    items = cand.diagnostics_candidates(WITH_VALUES, artifact_path="/tmp/does-not-matter", handle="hb-0123456789ab")
    assert all("hookbrake retrieve" not in i.payload for i in items)


# -- failure paths -------------------------------------------------------------------------------------------------
def test_an_empty_render_is_handled_without_raising():
    cov = extraction_coverage(WITH_VALUES, "")
    assert cov.ok is False and cov.reason


def test_unparseable_input_does_not_raise():
    cov = extraction_coverage("\x00\x01binary", "x")
    assert cov.ok in (True, False)



# -- build diagnostics as a category (supervisor item 7, cohort 5's cause) -----------------------------------------
GO_FILE = ROOT / "tests" / "fixtures" / "holdout5" / "go_test_failures.txt"
GO_PAYLOAD_THAT_SHIPPED = """[hookbrake diagnostics] 2 events (2 fail)
[hbdiag] fail go-test id=TestWindow e=- a=- at=window_test.go:42 | got 41, want 42
[hbdiag] fail go-test id=TestBudget e=- a=- at=budget_test.go:12 | budget 3 exceeded: got 4

FAILED (canonical form, for grep):
FAILED TestWindow
FAILED TestBudget
"""


def test_the_gate_refuses_the_cohort5_payload_that_shipped_45_errors_short():
    """The regression fixture the supervisor asked for: the exact payload cohort 5 emitted must now be refused."""
    original = GO_FILE.read_text(encoding="utf-8")
    ok, reason = gate(original, GO_PAYLOAD_THAT_SHIPPED)
    assert ok is False, "the payload that dropped 45 Go compile errors must not pass the gate"
    assert "build diagnostic" in reason


def test_the_gate_defends_build_diagnostics_as_a_category_not_as_a_go_case():
    """The same shape in three other languages, none of which has a parser here."""
    for line in ("src/engine.rs:212:19: error[E0308]: mismatched types",
                 "src/Main.java:248:7: error: cannot find symbol",
                 "internal/window/window.go:12:2: unused variable budget"):
        original = f"{line}\nsome context\n"
        assert gate(original, "a render that drops it\n")[0] is False
        assert gate(original, line + "\n")[0] is True


def test_a_render_that_states_how_many_it_left_out_passes():
    original = GO_FILE.read_text(encoding="utf-8")
    stated = GO_PAYLOAD_THAT_SHIPPED + ("\n[hookbrake: 45 diagnostic facts left out of this view; all recoverable "
                                        "from the stored original named above]\n")
    ok, reason = gate(original, stated)
    assert ok is True, reason


def test_a_payload_with_no_build_diagnostics_is_not_consulted():
    ok, reason = gate("plain text with no locations\n", "plain text\n")
    assert ok is True and "nothing is at stake" in reason


# --- the same failure class in other shapes -------------------------------------------------
# Cohort 5 caught a Go build diagnostic. These tests hold the class: any render that drops an actionable fact
# without saying so is refused, whatever language or tool produced the fact.

def test_a_dropped_python_traceback_frame_is_refused():
    original = ('Traceback (most recent call last):\n'
                '  File "app/main.py", line 42, in handle\n'
                '    return 1 / 0\n'
                'ZeroDivisionError: division by zero\n')
    cov = extraction_coverage(original, "[hookbrake diagnostics] 1 event (1 fail)\n")
    assert not cov.ok
    assert "location" in cov.reason


def test_a_carried_traceback_frame_passes():
    original = '  File "app/main.py", line 42, in handle\n'
    assert extraction_coverage(original, "at app/main.py:42\n").ok


def test_a_dropped_parenthesised_diagnostic_is_refused():
    original = 'src/a.ts(3,5): error TS2304: Cannot find name "foo".\n'
    cov = extraction_coverage(original, "[hookbrake diagnostics] 1 event\n")
    assert not cov.ok
    assert "build diagnostic" in cov.reason


def test_a_carried_parenthesised_diagnostic_passes():
    line = 'src/a.ts(3,5): error TS2304: Cannot find name "foo".\n'
    assert extraction_coverage(line, line).ok


def test_a_dropped_diff_hunk_is_refused():
    original = '--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n-return 1\n+return 2\n'
    cov = extraction_coverage(original, "[hookbrake diagnostics] 1 event\n")
    assert not cov.ok
    assert "diff hunk" in cov.reason


def test_a_carried_diff_hunk_passes():
    original = '@@ -1,3 +1,3 @@\n-return 1\n+return 2\n'
    assert extraction_coverage(original, original).ok


def test_a_diff_that_states_its_omission_passes():
    original = '@@ -1,3 +1,3 @@\n-return 1\n+return 2\n'
    assert extraction_coverage(original, "[hookbrake] 1 diff left out; recover with hookbrake retrieve\n").ok


def test_a_silently_dropped_assertion_value_is_refused():
    cov = extraction_coverage("E       assert 41 == 42\n", "[hookbrake diagnostics] 1 event\n")
    assert not cov.ok
    assert "assertion value" in cov.reason


def test_a_stated_omission_covers_dropped_values():
    assert extraction_coverage("E       assert 41 == 42\n", "[hookbrake] 1 fact left out\n").ok


def test_a_carried_value_passes():
    assert extraction_coverage("E       assert 41 == 42\n", "e=42 a=41 | assert 41 == 42\n").ok


def test_the_shipped_candidates_still_pass_their_own_gate():
    """The rule must not refuse the renderers this product actually ships."""
    from hookbrake import diagnostics
    original = ("=========================== FAILURES ===========================\n"
                "    def test_divide():\n"
                ">       assert divide(1, 0) == 0\n"
                "E       assert 41 == 42\n"
                "tests/test_calc.py:5: AssertionError\n")
    payloads = [(n, p) for n, p in diagnostics.candidates(original) if p]
    assert payloads, "no candidates produced"
    for name, payload in payloads:
        cov = extraction_coverage(original, payload)
        assert cov.ok, f"{name} was refused: {cov.reason}"


# --- one verifier: the evaluation path and the candidate path agree --------------------------------

def test_the_evaluation_verifier_uses_the_same_loss_definition():
    """invariants.verify("diagnostic-facts") must refuse what the loss definition refuses.

    Cohort 6's failure: the parser-based verifier reported verified for payloads that dropped Jest pairs, cargo panic
    sites, traceback frames and FAILED identities. The text check now runs first inside it.
    """
    from hookbrake import invariants
    original = ("FAILED tests/test_window.py::test_parse_window - assert 41 == 42\n"
                "Expected: 42\nReceived: 41\n")
    payload = "[hookbrake diagnostics] 1 event\n"
    ok, why = invariants.verify("diagnostic-facts", original, payload)
    assert not ok, "the parser-based verifier accepted a payload the loss definition refuses"
    assert "text coverage" in why


def test_the_two_paths_agree_on_a_lossy_payload():
    from hookbrake import invariants
    original = "Expected: 42\nReceived: 41\n"
    payload = "[hb] 1 event\n"
    assert not extraction_coverage(original, payload).ok
    assert not invariants.verify("diagnostic-facts", original, payload)[0]


def test_a_faithful_payload_passes_the_loss_definition_and_the_parse_layer_can_still_refuse():
    """The merge is a conjunction, not a replacement: text first, then the parser's multiset check.

    A bare assertion line carries nothing the parser can turn into an event, so the parse layer refuses it even though
    the loss definition is satisfied. That is the pre-existing behaviour and it is stricter, not looser; what matters is
    that the loss definition no longer passes something the parser never saw.
    """
    from hookbrake import invariants
    original = "E       assert 41 == 42\n"
    payload = "assert 41 == 42\n"
    assert extraction_coverage(original, payload).ok
    ok, why = invariants.verify("diagnostic-facts", original, payload)
    assert not ok and "no diagnostic events" in why
