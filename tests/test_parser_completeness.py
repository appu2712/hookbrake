"""Sixth directive: completeness is checked against the ORIGINAL output, not against the events already extracted."""

from __future__ import annotations

from hookbrake.parsers import parse
from hookbrake.parsers.verify import is_complete, verify

LOG = """=== test session starts ===
tests/test_a.py::test_one FAILED
tests/test_a.py::test_two FAILED
E   assert 1 == 2
ERROR: could not connect to the database at db.internal:5432
=== 2 failed, 5 passed in 0.40s ===
"""


def test_a_transformation_that_keeps_everything_is_complete():
    result = parse(LOG)
    assert result is not None and result.events
    report = verify(LOG, LOG, result.events)
    assert report.complete, report.to_dict()


def test_a_dropped_extracted_event_is_caught():
    result = parse(LOG)
    transformed = LOG.replace("tests/test_a.py::test_two FAILED", "")
    report = verify(LOG, transformed, result.events)
    assert not report.complete
    assert report.missing_events


def test_a_dropped_unrecognised_diagnostic_line_is_caught():
    """This is the gap the old verifier had: the database error was never an event, so nothing compared it."""
    result = parse(LOG)
    transformed = LOG.replace("ERROR: could not connect to the database at db.internal:5432\n", "")
    report = verify(LOG, transformed, result.events)
    assert not report.complete
    assert report.missing_unrecognised
    assert "db.internal" in report.missing_unrecognised[0]
    assert "unrecognised" in report.reason


def test_a_digest_that_keeps_the_unrecognised_line_stays_complete():
    result = parse(LOG)
    transformed = ("tests/test_a.py::test_one FAILED\ntests/test_a.py::test_two FAILED\n"
                   "E   assert 1 == 2\nERROR: could not connect to the database at db.internal:5432\n"
                   "=== 2 failed, 5 passed in 0.40s ===\n")
    assert is_complete(LOG, transformed, result.events)


def test_empty_original_is_trivially_complete():
    assert is_complete("", "", [])


def test_the_report_explains_itself_for_a_register():
    result = parse(LOG)
    report = verify(LOG, "nothing diagnostic here at all\n", result.events)
    assert not report.complete
    assert report.reason
    assert report.to_dict()["complete"] is False
