"""Section 4 usage collectors: cumulative counters counted once, and contracts marked for what they are.

The trap the review named is a cumulative session counter read twice and counted twice, which inflates the usage
that the net-benefit controller is supposed to trust. These tests are written before the collector, and the first
one is the trap itself.

The second rule is honesty about verification: a contract written from documentation, on a host that cannot be
installed here, is `documented-unverified`, not tested. The tests assert that status is recorded per host rather
than inferred from the code compiling.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import usage_collect as uc  # noqa: E402


def _snap(total, **kw):
    return uc.CumulativeSnapshot(session_key="sess-1", **total, **kw)


# ------------------------------------------------------------------ the trap: read twice, count once

def test_same_cumulative_record_read_twice_is_counted_once():
    ledger = uc.CumulativeLedger()
    first, why1 = ledger.observe(_snap({"fresh_input": 1000, "cache_read": 0, "cache_write": 0, "output": 200}))
    second, why2 = ledger.observe(_snap({"fresh_input": 1000, "cache_read": 0, "cache_write": 0, "output": 200}))
    assert first.fresh_input == 1000 and first.output == 200
    assert why1 == "first observation"
    assert second.fresh_input == 0 and second.output == 0
    assert why2 == "duplicate observation"


def test_growing_cumulative_record_counts_only_the_increment():
    ledger = uc.CumulativeLedger()
    ledger.observe(_snap({"fresh_input": 1000, "cache_read": 0, "cache_write": 0, "output": 200}))
    delta, why = ledger.observe(_snap({"fresh_input": 1600, "cache_read": 0, "cache_write": 0, "output": 350}))
    assert delta.fresh_input == 600
    assert delta.output == 150
    assert why == "increment"


def test_counter_reset_counts_the_new_record_not_a_negative():
    ledger = uc.CumulativeLedger()
    ledger.observe(_snap({"fresh_input": 5000, "cache_read": 0, "cache_write": 0, "output": 900}))
    delta, why = ledger.observe(_snap({"fresh_input": 400, "cache_read": 0, "cache_write": 0, "output": 50}))
    assert delta.fresh_input == 400 and delta.output == 50
    assert why == "counter reset"


def test_separate_sessions_do_not_share_a_counter():
    ledger = uc.CumulativeLedger()
    a, _ = ledger.observe(uc.CumulativeSnapshot(session_key="a", fresh_input=10, cache_read=0, cache_write=0, output=1))
    b, _ = ledger.observe(uc.CumulativeSnapshot(session_key="b", fresh_input=10, cache_read=0, cache_write=0, output=1))
    assert a.fresh_input == 10 and b.fresh_input == 10


def test_unknown_fields_stay_unknown_in_the_delta():
    ledger = uc.CumulativeLedger()
    ledger.observe(_snap({"fresh_input": 100, "cache_read": None, "cache_write": None, "output": 10}))
    delta, _ = ledger.observe(_snap({"fresh_input": 150, "cache_read": None, "cache_write": None, "output": 20}))
    assert delta.fresh_input == 50
    assert delta.cache_read is None          # unknown stays unknown, never zero
    assert delta.coverage == "partial"


# ------------------------------------------------------------------ contracts: status is a fact, not a hope

def test_every_host_contract_records_its_status_and_version():
    for host in ("claude", "codex", "gemini"):
        c = uc.HOST_CONTRACTS[host]
        assert c.status == "documented-unverified", host
        assert c.checked_against, host          # says what it was checked against, even if that is "docs only"
        assert c.fields, host                   # names the fields it reads
        assert c.surface, host                  # names the documented surface
        assert c.wiring, host                   # says what it would take to wire it up


def test_codex_per_turn_usage_keeps_unknown_and_does_not_double_count_cached_input():
    u = uc.from_codex_turn({"input_tokens": 1200, "cached_input_tokens": 1000,
                            "cache_write_input_tokens": 0, "output_tokens": 300,
                            "reasoning_output_tokens": 100})
    assert u.fresh_input == 200              # input_tokens is inclusive of the cached part
    assert u.cache_read == 1000
    assert u.output == 300 and u.reasoning == 100
    assert u.source == "provider"


def test_claude_statusline_usage_keeps_unknown_for_missing_fields():
    u = uc.from_claude_statusline({"context_window": {"used_tokens": 4200, "total_tokens": 200000}})
    assert u.total == 4200
    assert u.fresh_input is None             # the status line does not break it down
    assert u.coverage == "unknown"


def test_gemini_stats_usage_reads_the_documented_fields():
    u = uc.from_gemini_stats({"models": {"gemini-2.5-pro": {"tokens": {"input": 900, "cached": 100, "output": 250}}}})
    assert u.fresh_input == 800
    assert u.cache_read == 100
    assert u.output == 250


# ------------------------------------------------------------------ transcript ingestion

def _claude_line(uuid, message_id, usage, kind="assistant"):
    import json
    return json.dumps({"type": kind, "uuid": uuid, "message": {"id": message_id, "usage": usage}})


def test_claude_transcript_gives_the_split_and_counts_each_reply_once():
    """One reply is written under several uuids with one message.id and the usage repeated on each copy."""
    usage = {"input_tokens": 10, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 90,
             "output_tokens": 50}
    lines = [_claude_line("u1", "msg_1", usage), _claude_line("u2", "msg_1", usage),
             _claude_line("u3", "msg_1", usage), _claude_line("u4", "msg_2", usage),
             json.dumps({"type": "user", "uuid": "u5", "message": {"role": "user"}})]
    total, note = uc.ingest_claude_transcript(lines)
    assert total.fresh_input == 20            # two replies, not four copies
    assert total.cache_read == 1800
    assert total.cache_write == 180
    assert total.output == 100
    assert "2 duplicate copies skipped" in note


def test_claude_transcript_records_without_a_message_id_are_still_counted():
    import json
    usage = {"input_tokens": 5, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 1}
    lines = [json.dumps({"type": "assistant", "uuid": "a", "message": {"usage": usage}}),
             json.dumps({"type": "assistant", "uuid": "b", "message": {"usage": usage}})]
    total, _ = uc.ingest_claude_transcript(lines)
    assert total.output == 2


def test_codex_jsonl_counts_a_repeated_cumulative_block_once():
    import json
    block = {"type": "token_count", "total_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800,
                                                          "output_tokens": 100, "reasoning_output_tokens": 20}}
    lines = [json.dumps(block), json.dumps(block)]
    total, _ = uc.ingest_codex_jsonl(lines)
    assert total.fresh_input == 200           # one increment of 200, not two
    assert total.cache_read == 800
    assert total.output == 100


def test_codex_jsonl_sums_per_turn_usage_events():
    import json
    turn = {"type": "item.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 40,
                                                "cache_write_input_tokens": 0, "output_tokens": 10,
                                                "reasoning_output_tokens": 2}}
    total, note = uc.ingest_codex_jsonl([json.dumps(turn), json.dumps(turn)])
    assert total.fresh_input == 120           # 60 + 60, input already split from cached
    assert total.output == 20
    assert "2 usage records" in note


# ------------------------------------------------------------------ the gemini route
def test_gemini_json_run_file_is_parsed_from_a_redirected_stdout(tmp_path):
    import json
    run = tmp_path / "gemini-run.json"
    run.write_text(json.dumps({"response": "done", "stats": {"models": {
        "gemini-2.5-pro": {"tokens": {"input": 900, "cached": 100, "output": 250}}}}}))
    usage, note = uc.from_gemini_run_file(run)
    assert usage.fresh_input == 800 and usage.cache_read == 100 and usage.output == 250
    assert "1 model entries" in note


def test_gemini_stream_json_finds_the_event_carrying_stats(tmp_path):
    import json
    run = tmp_path / "gemini-stream.jsonl"
    run.write_text("\n".join([
        json.dumps({"type": "message", "text": "working"}),
        json.dumps({"type": "result", "stats": {"models": {
            "gemini-2.5-flash": {"tokens": {"input": 100, "cached": 0, "output": 20}}}}}),
    ]))
    usage, _ = uc.from_gemini_run_file(run)
    assert usage.fresh_input == 100 and usage.output == 20


def test_a_gemini_run_without_token_fields_stays_unknown(tmp_path):
    import json
    run = tmp_path / "gemini-empty.json"
    run.write_text(json.dumps({"response": "done", "stats": {}}))
    usage, note = uc.from_gemini_run_file(run)
    assert usage.coverage == "unknown" and usage.fresh_input is None
    assert "stays unknown" in note
