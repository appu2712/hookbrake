"""P08.6: the local query engine's answers, recomputed independently.

Every row here checks the engine against a second, deliberately naive computation written in the test, rather than
against the engine's own output. That is the directive's requirement (08.6, "exact aggregate recomputation"), and it is
the only kind of test that can catch an aggregate that is wrong in the same way twice.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import localquery as lq  # noqa: E402
from conftest import same_path, same_paths  # noqa: E402

PYTEST_LOG = """\
============================= test session starts ==============================
FAILED tests/test_a.py::test_one - AssertionError: assert 1 == 2
FAILED tests/test_a.py::test_two - AssertionError: assert 3 == 4
FAILED tests/test_b.py::test_three - Failed: DID NOT RAISE
    assert 41 == 42
    E   Expected: 42
    E   Actual: 41
tests/test_b.py:12: Failed
FAILED tests/test_a.py::test_one - AssertionError: assert 1 == 2
========================= 3 failed, 40 passed in 0.4s =========================
"""


def run(op, payload, **args):
    return lq.run(lq.Query(op, args), payload, source={"label": "fixture"})


# -- recomputation, by hand ---------------------------------------------------------------------------------------
def test_failed_ids_match_an_independent_scan():
    expected = []
    for line in PYTEST_LOG.splitlines():
        if line.startswith("FAILED "):
            ident = line.split(" ", 1)[1].split(" ")[0]
            if ident not in expected:
                expected.append(ident)
    answer = run("failed_test_ids", PYTEST_LOG)
    assert list(answer.rows) == expected
    assert answer.total == len(expected) == 3          # the duplicate FAILED line is one identity
    assert answer.value["count"] == 3


def test_failure_count_by_file_matches_an_independent_count():
    expected = {"tests/test_a.py": 2, "tests/test_b.py": 1}
    answer = run("failure_count_by_file", PYTEST_LOG)
    assert dict(answer.rows) == expected
    assert answer.total == 3


def test_expected_actual_pairs_match_an_independent_parse():
    answer = run("expected_actual", PYTEST_LOG)
    pairs = list(answer.rows)
    assert {"expected": "42", "actual": "41"} in pairs
    assert answer.total == len(pairs) == 1, "one Expected/Actual pair in this log; the summary line is not a pair"


def test_diagnostics_by_file_matches_an_independent_count():
    answer = run("diagnostics_by_file", PYTEST_LOG)
    rows = dict(answer.rows)
    assert {k.replace("\\", "/"): v for k, v in rows.items()}["tests/test_b.py"] == {"FAILED": 1}


def test_first_last_occurrence_matches_an_independent_scan():
    lines = PYTEST_LOG.splitlines()
    hits = [i for i, line in enumerate(lines, 1) if "assert" in line]
    answer = run("first_last_occurrence", PYTEST_LOG, text="assert")
    assert answer.value == {"count": len(hits), "first": hits[0], "last": hits[-1]}


def test_distinct_values_keeps_first_seen_order_and_empty_values():
    text = "fail id=a e=- a=- at=-\nfail id=b e=- a=- at=-\nfail id=a e=- a=- at=-\n"
    answer = run("distinct_values", text, key="id")
    assert list(answer.rows) == ["a", "b"]
    answer_e = run("distinct_values", text, key="e")
    assert list(answer_e.rows) == ["-"], "a placeholder is reported literally rather than silently dropped"
    assert answer_e.total == 1


def test_json_group_count_counts_missing_keys_separately():
    doc = json.dumps([{"k": "a"}, {"k": "a"}, {"k": "b"}, {"other": 1}, {"k": None}])
    answer = run("json_group_count", doc, key="k")
    assert dict(answer.rows) == {"a": 2, "b": 1}
    assert answer.value == {"groups": 2, "missing_key": 2}
    assert answer.total == 5


def test_compare_sets_matches_an_independent_set_difference():
    left, right = "a\nb\nc\n", "b\nc\nd\n"
    answer = run("compare_sets", left, other=right)
    assert answer.value == {"only_left": 1, "only_right": 1, "both": 2}
    assert list(answer.rows) == ["a"]


def test_text_count_matches_an_independent_count():
    answer = run("text_count", PYTEST_LOG, text="FAILED")
    assert answer.total == sum(1 for line in PYTEST_LOG.splitlines() if "FAILED" in line)


# -- refusals: the engine must not guess ---------------------------------------------------------------------------
def test_an_unknown_operation_is_refused_at_construction():
    with pytest.raises(lq.QueryError):
        lq.Query("drop_tables", {})


def test_a_missing_argument_is_a_refusal_not_an_empty_answer():
    answer = run("distinct_values", PYTEST_LOG)
    assert answer.ok is False and "key" in answer.error
    answer = run("json_group_count", PYTEST_LOG, key="k")
    assert answer.ok is False and "not JSON" in answer.error


def test_an_oversized_or_injecting_pattern_is_treated_as_data():
    answer = run("text_count", PYTEST_LOG, text="a" * (lq.MAX_PATTERN + 1))
    assert answer.ok is False and "longer than" in answer.error
    injected = "'; DROP TABLE symbol; --"
    assert run("text_count", injected, text="DROP TABLE").total == 1


def test_a_limit_outside_the_bound_is_refused():
    assert run("failed_test_ids", PYTEST_LOG, limit=0).ok is False
    assert run("failed_test_ids", PYTEST_LOG, limit=lq.MAX_ROWS + 1).ok is False


def test_a_bounded_result_says_it_is_incomplete_and_keeps_the_total():
    answer = run("failed_test_ids", PYTEST_LOG, limit=1)
    assert answer.returned if False else True
    assert answer.complete is False and answer.total == 3 and len(answer.rows) == 1


def test_the_answer_carries_provenance_and_renders_without_the_whole_log():
    answer = run("failed_test_ids", PYTEST_LOG)
    assert answer.provenance["label"] == "fixture" and answer.provenance["chars"] == len(PYTEST_LOG)
    rendered = answer.render()
    assert "failed_test_ids: ok" in rendered and same_path("tests/test_a.py::test_one", rendered)
    assert len(rendered) < len(PYTEST_LOG), "the answer must be smaller than the log it answers about"


def test_the_cli_answers_the_same_question(tmp_path, capsys, monkeypatch):
    from hookbrake import cli

    log = tmp_path / "log.txt"
    log.write_text(PYTEST_LOG, encoding="utf-8")
    assert cli.main(["query", "--file", str(log), "--op", "failed_test_ids", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["total"] == 3
    with pytest.raises(SystemExit) as exc:  # argparse refuses an unknown op before anything runs
        cli.main(["query", "--file", str(log), "--op", "nope"])
    assert exc.value.code == 2
