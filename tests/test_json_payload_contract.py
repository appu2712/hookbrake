"""A machine-readable payload must survive compaction as the same value, or not be touched at all.

Directive 01.4 forbids a JSON payload gaining a plaintext footer or an invented field, and 325 lists the negative
controls this file covers: duplicate keys, invalid JSON, non-finite constants, a huge single line, and ndjson. The
contract tested here is about the value, not the bytes: a compacted JSON payload must parse to exactly the value it
started as, and a payload the compactor cannot prove it understands must be passed through unchanged.
"""
from __future__ import annotations

import json

import pytest

from hookbrake.compactor import compact_output

BIG_OBJECT = json.dumps({f"key_{i}": {"name": f"item {i}", "ok": i % 3 == 0, "values": list(range(6))}
                         for i in range(60)}, indent=2)
BIG_ARRAY = json.dumps([{"id": i, "path": f"/tmp/f{i}.txt", "status": "ok"} for i in range(200)], indent=2)
NDJSON = "\n".join(json.dumps({"i": i, "v": "x" * 20}) for i in range(60)) + "\n"


@pytest.mark.parametrize("payload", [BIG_OBJECT, BIG_ARRAY], ids=["object", "array"])
@pytest.mark.parametrize("shapes", [False, True], ids=["shapes-off", "shapes-on"])
def test_a_compacted_json_payload_keeps_its_exact_value_and_gains_no_footer(payload, shapes):
    result = compact_output(payload, threshold_chars=500, min_input_chars=0, shapes=shapes)
    assert json.loads(result.text) == json.loads(payload), "the value must be identical, whatever the strategy"
    assert "hookbrake" not in result.text.lower(), "no footer, marker or notice may appear inside a JSON payload"
    if result.was_compacted:
        assert result.final_chars < result.original_chars
        assert result.strategy.startswith("json"), result.strategy


def test_ndjson_is_passed_through_byte_identical():
    result = compact_output(NDJSON, threshold_chars=500, min_input_chars=0, shapes=True)
    assert result.was_compacted is False
    assert result.text == NDJSON, "every line of an ndjson stream must survive exactly"


def test_duplicate_keys_are_not_silently_merged_or_dropped():
    payload = '{"a": 1, "a": 2, "b": 3}'
    result = compact_output(payload, threshold_chars=10, min_input_chars=0, shapes=True)
    assert result.was_compacted is False and result.text == payload, (
        "a payload with duplicate keys has more than one meaning; rewriting it would choose one silently")


def test_non_finite_constants_are_not_treated_as_machine_readable():
    payload = '{"a": NaN, "b": 1}'
    result = compact_output(payload, threshold_chars=10, min_input_chars=0, shapes=True)
    assert result.was_compacted is False and result.text == payload


def test_invalid_json_is_never_reported_as_a_lossless_json_rewrite():
    payload = '{"a": 1, "b": "unterminated'
    result = compact_output(payload, threshold_chars=10, min_input_chars=0, shapes=True)
    assert not result.strategy.startswith("json"), result.strategy
    assert payload in result.text or result.text == payload


def test_a_huge_single_line_json_payload_does_not_crash_or_corrupt():
    payload = '{"k": "' + "y" * 200_000 + '"}'
    result = compact_output(payload, threshold_chars=500, min_input_chars=0, shapes=True)
    assert json.loads(result.text) == json.loads(payload)
    # Removing whitespace is lossless for the value; what must never happen is a truncated or annotated payload.
    assert len(result.text) >= len(payload) - 2
    assert result.text.startswith('{"k"') and result.text.endswith('"}')
    assert "hookbrake" not in result.text.lower()
