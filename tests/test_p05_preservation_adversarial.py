"""P05: preservation proof has to cover the case that already failed.

The known failure is the middle cut: decisive value lines (`E   assert expected == actual`) removed from the middle of
a pytest failure block, leaving a digest that looks complete and is not. These tests assert the contract rather than the
implementation: a candidate that would drop a decisive line must lose to pass-through, and native must always be
available. A failure here is a finding, not a test to loosen.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake.compactor import compact_output  # noqa: E402


def _log_with_decisive_values_in_the_middle(n_failures: int = 12, padding: int = 40) -> str:
    """A pytest log whose failures carry unique expected/actual values, buried in the middle of each E block."""
    out = ["============================= test session starts ============================="]
    for i in range(n_failures):
        out.append(f"tests/test_cart.py::test_total_{i} ____")
        out.append(f"    def test_total_{i}():")
        out.append("        cart = Cart()")
        for p in range(padding):
            out.append(f"        cart.add(item_{p}, price={p * 1000})")
        # the decisive pair, deliberately not at the start or the end of the block
        out.append(f"E       assert 9876{i:02d} == 1234{i:02d}")
        out.append("E        +  where 9876" + f"{i:02d}" + " = Cart().total")
        for p in range(padding):
            out.append(f"        # trailing context line {p}")
        out.append(f"tests/test_cart.py:{200 + i}: AssertionError")
    out.append("=========================== short test summary info ===========================")
    for i in range(n_failures):
        out.append(f"FAILED tests/test_cart.py::test_total_{i} - AssertionError: assert 9876{i:02d} == 1234{i:02d}")
    out.append(f"{n_failures} failed in 3.21s")
    return "\n".join(out) + "\n"


def _decisive_values(log: str):
    return [line.strip() for line in log.splitlines() if line.startswith("E       assert ")]


@pytest.mark.parametrize("threshold", [1500, 2500, 5000])
def test_a_candidate_never_drops_a_decisive_value_line(tmp_path, threshold):
    log = _log_with_decisive_values_in_the_middle()
    assert len(log) > 8000, "the fixture must be past the size where a digest can pay for itself"
    res = compact_output(log, threshold_chars=threshold, min_input_chars=0, artifacts_dir=tmp_path)
    if not res.was_compacted:
        # Declining is the correct answer when the detail cannot be kept: pass-through beats a lossy digest.
        assert res.text == log
        return
    emitted = res.text
    missing = [v for v in _decisive_values(log) if v not in emitted]
    assert not missing, (
        f"strategy {res.strategy} dropped {len(missing)} decisive value line(s), e.g. {missing[:2]!r}. "
        "A candidate that drops them must lose to pass-through.")


def test_pass_through_is_always_available(tmp_path):
    log = _log_with_decisive_values_in_the_middle()
    res = compact_output(log, threshold_chars=10_000_000, min_input_chars=0, artifacts_dir=tmp_path)
    assert not res.was_compacted
    assert res.text == log


def test_a_short_output_is_never_digested_below_the_floor(tmp_path):
    log = "short output\n" * 40
    res = compact_output(log, threshold_chars=10, min_input_chars=10_000, artifacts_dir=tmp_path)
    assert not res.was_compacted
    assert res.text == log


def test_a_digest_that_is_not_smaller_is_refused(tmp_path):
    log = _log_with_decisive_values_in_the_middle(n_failures=2, padding=2)
    res = compact_output(log, threshold_chars=10, min_input_chars=0, artifacts_dir=tmp_path)
    if res.was_compacted:
        assert len(res.text) < len(log), "a compaction that did not shrink the output must not be emitted"
