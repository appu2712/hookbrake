"""Both caps enforced together: runs and tokens, with void and failed runs counting against both."""
from __future__ import annotations

import pytest

from hookbrake.runbudget import RunBudget


def test_a_run_is_refused_once_the_run_count_is_used_up_even_with_tokens_to_spare():
    b = RunBudget(name="stage", max_runs=2, max_tokens=1_000_000)
    b.record(10, "valid")
    b.record(10, "valid")
    gate = b.can_start(estimated_tokens=1_000)
    assert not gate.ok
    assert "authorised runs" in gate.reason


def test_a_run_is_refused_when_it_would_pass_the_token_budget_even_with_runs_to_spare():
    b = RunBudget(name="stage", max_runs=100, max_tokens=1_000)
    b.record(900, "valid")
    gate = b.can_start(estimated_tokens=200)
    assert not gate.ok
    assert "token budget" in gate.reason


def test_neither_cap_overrides_the_other():
    b = RunBudget(name="stage", max_runs=1, max_tokens=10)
    b.record(10_000, "void")
    assert b.exhausted() in ("run count", "token budget")
    assert not b.can_start(0).ok


@pytest.mark.parametrize("kind", ["valid", "void", "diagnostic", "failed"])
def test_every_kind_of_run_counts_against_both_caps(kind):
    b = RunBudget(name="stage", max_runs=5, max_tokens=1_000)
    b.record(300, kind)
    assert b.runs_used == 1
    assert b.tokens_used == 300
    assert b.by_kind[kind] == 1


def test_an_unknown_kind_is_refused_rather_than_silently_counted():
    b = RunBudget(name="stage", max_runs=5, max_tokens=1_000)
    with pytest.raises(ValueError):
        b.record(1, "something-else")


def test_the_budget_survives_a_round_trip_through_a_file(tmp_path):
    b = RunBudget(name="w3", max_runs=20, max_tokens=700_000)
    b.record(26_000, "valid", "explore native r1")
    b.record(25_000, "valid")
    path = tmp_path / "budget.json"
    b.save(path)
    again = RunBudget.load(path)
    assert again.runs_used == 2 and again.tokens_used == 51_000
    assert again.can_start(26_000).ok
