"""The lean digest: no head or tail context, and it only fires when it beats the agent's own habit."""

import json
import subprocess
import sys

import pytest

from hookbrake.compactor import compact_output, lean_digest_text

FAILING = """============================= test session starts ==============================
collected 140 items

tests/test_daterange.py ........................................F..      [ 30%]
tests/test_money.py ..........................................F....      [ 64%]
tests/test_pagination.py ...........................................F    [ 95%]

=================================== FAILURES ===================================
_____________________ test_last_day_belongs_to_the_period ______________________

    def test_last_day_belongs_to_the_period():
>       assert in_period(END, START, END) is True
E       assert False is True

tests/test_daterange.py:25: AssertionError
__________________ test_prorate_rounds_half_up[1000-2-3-667] ___________________

    def test_prorate_rounds_half_up(amount, used, period, expected):
>       assert prorate(amount, used, period) == expected
E       assert 666 == 667

tests/test_money.py:23: AssertionError
___________________________ test_page_count[10-3-4] ____________________________

    def test_page_count(total, per_page, expected):
>       assert page_count(total, per_page) == expected
E       assert 3 == 4

tests/test_pagination.py:43: AssertionError
=========================== short test summary info ============================
FAILED tests/test_daterange.py::test_last_day_belongs_to_the_period - assert ...
FAILED tests/test_money.py::test_prorate_rounds_half_up[1000-2-3-667] - asser...
FAILED tests/test_pagination.py::test_page_count[10-3-4] - assert 3 == 4
======================== 3 failed, 137 passed in 0.09s =========================
"""


def _padded(text: str, extra: int = 400) -> str:
    """Pad with passing noise so the log is above the 10,000-character digest floor."""
    return text + "\n" + "\n".join(f"tests/test_mod{i}.py ..... [{i % 100:3d}%]" for i in range(extra))


def _failures(text: str) -> list:
    return [ln for ln in text.splitlines() if ln.startswith("FAILED")]


def test_the_lean_digest_is_smaller_than_the_ordinary_one():
    log = _padded(FAILING)
    ordinary = compact_output(log, 2500)
    lean = compact_output(log, 2500, lean_digest=True, lean_compare_chars=1600)
    assert ordinary.was_compacted and lean.was_compacted
    assert len(lean.text) < len(ordinary.text), (len(lean.text), len(ordinary.text))
    assert lean.strategy.endswith("+lean"), lean.strategy


def test_the_lean_digest_never_exceeds_the_comparison_size():
    """The whole rule: it fires only when it is smaller than what the agent would have produced itself."""
    log = _padded(FAILING)
    for compare in (1600, 1200, 900, 800):
        res = compact_output(log, 2500, lean_digest=True, lean_compare_chars=compare)
        if res.was_compacted:
            assert len(res.text) < compare, (compare, len(res.text))


def test_every_failure_is_still_named():
    log = _padded(FAILING)
    ordinary = compact_output(log, 2500)
    lean = compact_output(log, 2500, lean_digest=True, lean_compare_chars=1600)
    assert lean.was_compacted
    assert _failures(lean.text) == _failures(ordinary.text)
    for line in _failures(ordinary.text):
        assert line in lean.text
    assert len(_failures(lean.text)) == 3


def test_it_declines_when_it_would_be_larger_than_the_habit():
    """Forty failures cannot fit in 1,600 characters, so nothing fires and the original passes through."""
    log = "\n".join(f"FAILED tests/test_x.py::test_case_{i} - assert {i} == {i + 1}" for i in range(40))
    log = _padded(log, extra=500)
    res = compact_output(log, 2500, lean_digest=True, lean_compare_chars=1600)
    assert res.was_compacted is False
    assert res.strategy == "lean-declined"
    assert res.text == log


def test_off_by_default():
    log = _padded(FAILING)
    res = compact_output(log, 2500)
    assert res.was_compacted and not res.strategy.endswith("+lean")


def test_the_helper_drops_context_and_keeps_evidence():
    ordinary = "[hookbrake: collapsed 2006 passing test items]\n" + FAILING + "\n[hookbrake: compacted 15,831 -> 2,384]"
    lean = lean_digest_text(ordinary)
    assert "[hookbrake: compacted" in lean
    assert "3 failed, 137 passed" in lean
    assert len(_failures(lean)) == 3
    assert "test session starts" not in lean


def test_the_switch_reaches_the_command_line_path(tmp_path):
    """`hookbrake compact --lean` is the same rule through the CLI, so the switch is reachable without a config edit."""
    log = tmp_path / "log.txt"
    log.write_text(_padded(FAILING))
    cfg = tmp_path / "hb"
    env = {"HOOKBRAKE_HOME": str(cfg), "PATH": "/usr/bin:/bin:/usr/local/bin"}
    base = [sys.executable, "-c",
            "import sys;sys.path[:]=[p for p in sys.path if p];from hookbrake.cli import main;sys.exit(main())"]
    out = subprocess.run(base + ["compact", str(log), "--threshold", "2500", "--lean"],
                         capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    assert "FAILED tests/test_money.py" in out.stdout
    assert len(out.stdout) < 1600, len(out.stdout)
