"""Sections 1-3 of the third directive: lexical JSON, finite validation, no artificial newline.

Written to pin the properties the directive asks for in both directions: the rejections it names, and positive
controls that must still be admitted, because a suite that only proves rejection would pass an implementation that
rejects everything.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake.netbenefit import Recovery, decide  # noqa: E402
from hookbrake.shapes import compact_json  # noqa: E402

_ROW = ('{"price": 1.5000, "measurement": 0.12345678901234567890123456789, "exponent": 1e-7, '
        '"negative_zero": -0, "name": "\\u0041", "description": "Keep   these   spaces"}')


def _big_json(rows: int = 8) -> str:
    return "[\n" + ",\n".join([_ROW] * rows) + "\n]"


# ------------------------------------------------------------------ 1. lexical JSON

def test_every_numeric_lexeme_and_escape_survives():
    out = compact_json(_big_json())
    assert out is not None
    for lexeme in ("1.5000", "0.12345678901234567890123456789", "1e-7", "-0", "\\u0041",
                   "Keep   these   spaces"):
        assert lexeme in out, lexeme
    assert "\n" not in out


def test_whitespace_inside_a_string_is_untouched():
    out = compact_json(_big_json())
    assert out is not None and '"description":"Keep   these   spaces"' in out


def test_malformed_and_duplicate_and_nonfinite_are_refused():
    assert compact_json('{"a": 1,}') is None
    assert compact_json("not json at all") is None
    assert compact_json('{"a": 1, "a": 2}' + " " * 200) is None
    assert compact_json('{"a": NaN}' + " " * 200) is None
    assert compact_json('{"a": 1e400}' + " " * 200) is None


def test_generation_and_admission_are_separate_decisions():
    """Fourth directive, section 1: the shape generates, the controller decides.

    `compact_json` returns the lexically compacted candidate whatever its size; whether emitting it pays is the
    controller's decision, and a three-item document loses on that decision, not on the shape's own guess.
    """
    from hookbrake import candidate as cand

    generated = compact_json("[1, 2, 3]")
    assert generated == "[1,2,3]"
    sel = cand.select("[1, 2, 3]", [cand.Candidate("json", generated, len(generated), cand.LEXICAL,
                                                   body=generated)])
    assert sel.name == "baseline" and sel.payload == "[1, 2, 3]"


# ------------------------------------------------------------------ 2. finite validation

def _bounded(**over):
    kw = dict(recovery=Recovery(0.0, 0, 0.0, 0), exposures=1, estimation_uncertainty=0.5,
              information_loss=False, extra_model_calls=0, extra_tool_calls=0, polling=0,
              fresh_cached_split="known", host_capability=0, calibration="heuristic-wide")
    kw.update(over)
    return kw


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -1, True, False, "100", None])
def test_an_invalid_safety_margin_is_rejected(bad):
    d = decide(original_tokens=40_000, optimized_tokens=8_000, safety_margin_tokens=bad, **_bounded())
    assert d.admitted is False
    assert "safety margin" in d.reason


def test_a_valid_safety_margin_still_admits_a_profitable_candidate():
    d = decide(original_tokens=40_000, optimized_tokens=8_000, safety_margin_tokens=100, **_bounded())
    assert d.admitted is True


@pytest.mark.parametrize("name", ["extra_model_calls", "extra_tool_calls", "polling"])
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1, True, "1"])
def test_nonfinite_or_negative_overhead_is_rejected(name, bad):
    d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded(**{name: bad}))
    assert d.admitted is False
    assert name in d.reason


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1])
def test_nonfinite_recovery_values_are_rejected(bad):
    d = decide(original_tokens=40_000, optimized_tokens=8_000,
               **_bounded(recovery=Recovery(bad, 100, 0.0, 0)))
    assert d.admitted is False
    assert "nonfinite" in d.reason or "negative" in d.reason


def test_an_integer_too_large_for_a_float_is_rejected_not_raised():
    d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded(extra_tool_calls=10 ** 400))
    assert d.admitted is False


def test_nan_does_not_slip_through_a_less_than_check():
    """`float("nan") < 0` is False, which is exactly why the comparison alone was not enough."""
    assert (float("nan") < 0) is False
    d = decide(original_tokens=40_000, optimized_tokens=8_000, **_bounded(extra_model_calls=float("nan")))
    assert d.admitted is False


# ------------------------------------------------------------------ 3. no artificial trailing newline

def test_the_buffered_path_emits_the_payload_without_adding_a_newline(tmp_path):
    import io
    import os
    from unittest import mock

    from hookbrake import wrapper
    from hookbrake.config import HookBrakeConfig

    cfg = HookBrakeConfig(home_dir=tmp_path / "hb")
    cfg.compact_threshold_chars = 2_000
    cfg.digest_min_chars = 0
    cfg.prefetch_definitions = False
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"HOOKBRAKE_WRAP_MODE": "hold"}):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", io.StringIO()):
            wrapper.run_wrapped_command([sys.executable, "-c", "print('hello', end='')"],
                                        session_id="s", cwd=str(tmp_path), config=cfg)
    assert out.getvalue() == "hello"
