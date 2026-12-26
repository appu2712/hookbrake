import json
import tempfile
import unittest
from pathlib import Path

from hookbrake.ceiling import analyze_transcript
from hookbrake.cli import main
from hookbrake.compactor import compact_output


def _agy_lines(events):
    return "\n".join(json.dumps(e) for e in events)


def _agy_fixture():
    big = "\n".join(["E   AssertionError: boom"] * 400)  # ~9.6k chars of repeated failure lines
    events = [
        {"event": "init", "conversation_id": "c1", "init": {"cwd": "/tmp/x", "tools": ["a", "b", "c"]}},
        {"event": "step_update", "step_update": {"step_type": "agent_response", "usage": {"input_tokens": 10000, "cache_read_tokens": 0, "output_tokens": 100, "thinking_tokens": 50}}},
        {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "run_command", "duration_seconds": 1.0, "tool_info": {"name": "run_command", "output": big}}},
        {"event": "step_update", "step_update": {"step_type": "agent_response", "usage": {"input_tokens": 3000, "cache_read_tokens": 10000, "output_tokens": 200}}},
        {"event": "step_update", "step_update": {"step_type": "tool", "tool_name": "read_file", "duration_seconds": 0.5, "tool_info": {"name": "read_file", "output": "x" * 100}}},
        {"event": "step_update", "step_update": {"step_type": "agent_response", "usage": {"input_tokens": 3000, "cache_read_tokens": 15000, "output_tokens": 300, "thinking_tokens": 25}}},
    ]
    return events, big


class TestCeilingAntigravity(unittest.TestCase):
    def test_decomposition_and_ceilings(self):
        events, big = _agy_fixture()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "run.jsonl"
            p.write_text(_agy_lines(events), encoding="utf-8")
            r = analyze_transcript(p)

        self.assertEqual(r.source_format, "antigravity")
        self.assertEqual(r.calls, 3)
        self.assertEqual(r.uncached_input_tokens, 16000)
        self.assertEqual(r.cache_read_tokens, 25000)
        self.assertEqual(r.output_tokens, 600)
        self.assertEqual(r.thinking_tokens, 75)
        self.assertEqual(r.total_tokens, 41600)
        self.assertEqual(r.tools_advertised, 3)
        self.assertEqual(r.tools_used, {"run_command": 1, "read_file": 1})
        self.assertEqual(r.tool_outputs, 2)
        self.assertEqual(r.tool_output_chars, len(big) + 100)
        # 0, not 1: this fixture's big output is about 9.6k characters, under the default compaction floor of
        # 10,000, so the runtime passes it through unchanged and counting it as savings was the defect (HB-09).
        # The report now names the floor it used, so this expectation can be read rather than guessed.
        self.assertEqual(r.compact_floor_chars, 10000)
        self.assertEqual(r.oversized_outputs, 0)
        self.assertEqual(r.first_call_input_tokens, 10000)
        self.assertEqual(r.fixed_block_reread_est, 20000)
        self.assertEqual(r.spike_calls, [])

        # Zero ceiling: big output weighed 3x (first read + 2 later calls), small one 2x.
        expected_zero = int((len(big) / 4) * 3 + (100 / 4) * 2)
        self.assertEqual(r.zero_ceiling_token_est, expected_zero)
        self.assertEqual(r.zero_ceiling_pct, round(100.0 * expected_zero / 41600, 1))

        # Measured ceiling: recomputed here from the same compactor the module uses.
        res = compact_output(big)
        self.assertTrue(res.was_compacted)  # fixture must stay compactable
        expected_measured = int(((len(big) - len(res.text)) / 4) * 3)
        self.assertEqual(r.measured_ceiling_token_est, expected_measured)
        self.assertGreater(r.measured_ceiling_token_est, 0)
        self.assertLess(r.measured_ceiling_token_est, r.zero_ceiling_token_est)

    def test_malformed_lines_tolerated(self):
        events, _big = _agy_fixture()
        raw = _agy_lines(events) + "\n{not json\n\n   \n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "run.jsonl"
            p.write_text(raw, encoding="utf-8")
            r = analyze_transcript(p)
        self.assertEqual(r.calls, 3)

    def test_missing_usage_fields_not_zeroed(self):
        events = [
            {"event": "step_update", "step_update": {"step_type": "agent_response", "usage": {"input_tokens": 1000}}},
            {"event": "step_update", "step_update": {"step_type": "agent_response", "usage": {"input_tokens": 2000, "cache_read_tokens": 500, "output_tokens": 50}}},
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "run.jsonl"
            p.write_text(_agy_lines(events), encoding="utf-8")
            r = analyze_transcript(p)
        self.assertEqual(r.calls_with_partial_usage, 1)
        self.assertEqual(r.cache_read_tokens, 500)
        self.assertEqual(r.output_tokens, 50)


class TestCeilingClaude(unittest.TestCase):
    def test_claude_format(self):
        records = [
            {"message": {"usage": {"input_tokens": 5000, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 0, "output_tokens": 100}, "content": []}},
            {"message": {"content": [{"type": "tool_result", "content": "y" * 8000}]}},
            {"message": {"usage": {"input_tokens": 100, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 7000, "output_tokens": 200}, "content": []}},
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.jsonl"
            p.write_text("\n".join(json.dumps(x) for x in records), encoding="utf-8")
            r = analyze_transcript(p)
        self.assertEqual(r.source_format, "claude")
        self.assertEqual(r.calls, 2)
        self.assertEqual(r.uncached_input_tokens, 8100)
        self.assertEqual(r.cache_read_tokens, 7000)
        self.assertEqual(r.output_tokens, 300)
        self.assertEqual(r.total_tokens, 15400)
        self.assertIsNone(r.tools_advertised)
        self.assertEqual(r.tool_output_chars, 8000)
        # weight 2: first read + 1 later call
        self.assertEqual(r.zero_ceiling_token_est, int((8000 / 4) * 2))
        self.assertEqual(r.zero_ceiling_pct, round(100.0 * 4000 / 15400, 1))

    def test_unsupported_format_raises(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.jsonl"
            p.write_text('{"foo": "bar"}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                analyze_transcript(p)


class TestCeilingCli(unittest.TestCase):
    def test_cli_directory_and_missing_path(self):
        events, _big = _agy_fixture()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "run.jsonl"
            p.write_text(_agy_lines(events), encoding="utf-8")
            self.assertEqual(main(["ceiling", td]), 0)
            self.assertEqual(main(["ceiling", td, "--json"]), 0)
        self.assertEqual(main(["ceiling", "/nonexistent/path.jsonl"]), 1)


if __name__ == "__main__":
    unittest.main()
