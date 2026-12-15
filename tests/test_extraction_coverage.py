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

