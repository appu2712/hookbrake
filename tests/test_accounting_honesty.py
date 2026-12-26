"""HB-09: the accounting and the estimator must describe the run they are attached to.

Three things were wrong at the head, and one audit claim did not hold:

- `ceiling` counted an output as oversized from 4,000 characters, while `compact_output` passes anything at or
  under `max(compact_min_input_chars, digest_min_chars)` through unchanged - 10,000 with the default config. So
  every output between 4,000 and 10,000 characters was counted as savings the user cannot get, and the printed
  label said ">= 4k chars" as if that were the rule.
- `tokens.exact_estimate` annotates its return as `Optional[TokenEstimate]` without importing `Optional`, so
  `typing.get_type_hints()` raised NameError on it. `harness.ArmSettings` had the same problem with `Tuple`.
- The audit's third claim - that `is_smaller(120-char ASCII, 100-char emoji)` returning False is a defect - does
  not hold: 100 emoji are about 100 tokens and 120 ASCII characters about 30, so refusing is the right answer, and
  the refusal comes from the interval rather than from a point estimate. That is pinned here as intended behaviour.
"""
from __future__ import annotations

import json
import typing
from pathlib import Path

from hookbrake import ceiling, harness, tokens
from hookbrake.config import HookBrakeConfig


def _transcript(path: Path, output_chars: int) -> Path:
    """A one-call transcript whose single tool result is `output_chars` long."""
    body = {
        "type": "assistant",
        "message": {
            "usage": {"input_tokens": 1200, "cache_read_input_tokens": 0, "output_tokens": 80},
            "content": [{"type": "tool_result", "content": "x" * output_chars}],
        },
    }
    path.write_text(json.dumps(body) + "\n", encoding="utf-8")
    return path


def test_the_ceiling_floor_is_the_floor_the_runtime_uses(tmp_path):
    """5,000 characters is under the default floor of 10,000, so compaction would not touch it."""
    report = ceiling.analyze_transcript(_transcript(tmp_path / "t.jsonl", 5000))

    assert report.compact_floor_chars == 10000
    assert report.oversized_outputs == 0, "an output the runtime passes through was counted as savings"


def test_an_output_over_the_floor_is_still_counted(tmp_path):
    """The other direction, so the fix cannot be 'count nothing'."""
    report = ceiling.analyze_transcript(_transcript(tmp_path / "t.jsonl", 12000))

    assert report.oversized_outputs == 1


def test_a_lowered_floor_moves_the_count_with_it(tmp_path):
    """A user who lowers the floor gets the outputs that floor would compact, not the default's."""
    cfg = HookBrakeConfig()
    cfg.compact_min_input_chars = 3000
    cfg.digest_min_chars = 3000

    report = ceiling.analyze_transcript(_transcript(tmp_path / "t.jsonl", 5000), config=cfg)

    assert report.compact_floor_chars == 3000
    assert report.oversized_outputs == 1


def test_the_type_hints_of_the_estimator_resolve():
    """An annotation that cannot be resolved is a promise the reader cannot check."""
    hints = typing.get_type_hints(tokens.exact_estimate)
    assert "return" in hints


def test_the_type_hints_of_the_harness_settings_resolve():
    hints = typing.get_type_hints(harness.ArmSettings)
    assert hints["always_on"] == typing.Tuple[str, ...]


def test_the_estimator_refuses_a_candidate_it_cannot_prove_is_smaller():
    """The audit called this a defect. It is the fail-closed rule working: different content classes, intervals
    that do not overlap is the only case where the comparison is allowed to say yes."""
    ascii_text = "a" * 120
    emoji_text = "\U0001F600" * 100

    assert tokens.estimate(emoji_text).expected > tokens.estimate(ascii_text).expected
    assert tokens.is_smaller(ascii_text, emoji_text) is False
    # And the interval is why: the candidate's upper bound is not below the original's lower bound.
    assert tokens.estimate(emoji_text).upper >= tokens.estimate(ascii_text).lower


def test_the_estimator_still_says_yes_when_the_candidate_is_clearly_smaller():
    original = "a" * 4000
    candidate = "a" * 400

    assert tokens.is_smaller(original, candidate) is True
