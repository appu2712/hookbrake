"""P08 08.3: the trace analysis, its safety rules, and the document it generates."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from hookbrake import efficiency as ef  # noqa: E402

import p08_efficiency as report  # noqa: E402

SYNTHETIC = ROOT / "tests" / "fixtures" / "traces" / "synthetic.jsonl"


def _report():
    return ef.analyse(ef.parse_corpus(SYNTHETIC.read_text(encoding="utf-8").splitlines()))


def test_the_synthetic_trace_is_classified_the_way_it_was_built():
    r = _report()
    assert r.total == 15
    assert r.writes == 1, "the redirection is the one write"
    assert r.opaque == 1, "python3 -c is opaque, not a read"
    assert r.recovery_calls == 1, "the artifact retrieval is the optimizer's own call"


def test_a_repeat_after_a_write_is_a_re_read_not_a_duplicate():
    """The a.py read appears three times, but the third follows a write, so only one repeat is wasted."""
    r = _report()
    a_reads = [o for o in r.duplicates if "sed -n '1,40p' src/a.py" in o.identity]
    assert a_reads and a_reads[0].count == 2 and a_reads[0].avoidable == 1


def test_a_tight_repeat_is_recorded_as_a_poll():
    r = _report()
    polls = [o for o in r.polls if "pytest" in o.identity]
    assert polls and polls[0].count == 3
    assert polls[0].avoidable == 0, "a poll is counted once, as a duplicate, not twice"


def test_no_batch_group_contains_a_write_opaque_or_recovery_command():
    """The safety rule: a recommendation that would batch a write is worse than no recommendation."""
    r = _report()
    assert r.batches, "the synthetic trace has independent reads to batch"
    forbidden = ("> out.txt", "python3 -c", "hookbrake artifact")
    for group in r.batches:
        for marker in forbidden:
            assert marker not in group.identity, f"a batch group contains {marker!r}"


def test_environment_probes_repeated_after_the_first_answer_are_counted():
    r = _report()
    assert len(r.env_probes) == 1 and r.env_probes[0].avoidable == 1


def test_analysis_is_deterministic():
    first, second = _report(), _report()
    assert [(o.kind, o.identity, o.count, o.avoidable) for o in first.batches] == \
           [(o.kind, o.identity, o.count, o.avoidable) for o in second.batches]


def test_an_empty_trace_is_not_a_crash_and_not_a_claim():
    r = ef.analyse([])
    assert r.total == 0 and r.avoidable_calls == 0


def test_the_committed_report_matches_a_fresh_generation():
    committed = report.DOC.read_text(encoding="utf-8")
    assert committed == report.render(), (
        "docs/audit/p08-efficiency-traces.md is stale: run `python tools/p08_efficiency.py --write`")


def test_the_report_labels_its_numbers_as_modelled_and_names_the_live_gap():
    text = report.DOC.read_text(encoding="utf-8")
    assert "Modelled, not measured" in text
    assert "BLOCKED" in text
    assert "Not a token or latency saving" in text
