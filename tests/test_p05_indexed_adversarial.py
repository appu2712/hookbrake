"""P05: the indexed candidate is the one that matters now (4,517 tokens against 8,406), so it gets its own proof.

The indexed candidate is a pointer: it replaces the log with an index of events and expects the reader to retrieve by
id. The failure mode is the same one the recovery pointer had: the answer depends on a record buried in the middle, the
candidate does not contain it, and the model is left holding a reference instead of a fact.

The contract asserted here: either the decisive record survives in the candidate, or the candidate is not admissible
(the verifier rejects it), and whatever IS emitted keeps the decisive value or a recovery route that a bounded
retrieval can serve.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import diagnostics  # noqa: E402
from hookbrake.compactor import compact_output  # noqa: E402

DECISIVE = "retry_limit"


def _log_with_a_decisive_record_in_the_middle(n: int = 60) -> str:
    lines = []
    for i in range(n):
        lines.append(f"src/mod{i}.c:{10 + i}:5: warning: unused variable 'tmp{i}' [-Wunused-variable]")
        lines.append(f"src/mod{i}.c:{10 + i}:5: note: declared here")
        if i == n // 2:
            lines.append("src/core/parser.c:412:9: error: 'cfg->retry_limit' undeclared (first use in this "
                         "function); expected retry_limit=7 but the struct field is missing")
            lines.append("   42 |     if (cfg->retry_limit > 7) {")
    return "\n".join(lines) + "\n"


def test_the_indexed_candidate_does_not_survive_without_the_decisive_record():
    """If the index drops the record, the verifier must reject it. A pointer is not a substitute for the fact."""
    log = _log_with_a_decisive_record_in_the_middle()
    cands = dict(diagnostics.candidates(log))
    assert "diagnostics-indexed" in cands, "the indexed candidate disappeared; this proof is about it"
    indexed = cands["diagnostics-indexed"]
    if DECISIVE in indexed:
        return  # it kept the record: nothing to prove here
    ok, reason = diagnostics.facts_preserved(log, indexed)
    assert ok is False, (
        "the indexed candidate dropped the decisive record and still passed verification: "
        f"{reason!r}")


def test_what_is_emitted_keeps_the_decisive_value_or_a_recovery_route(tmp_path):
    log = _log_with_a_decisive_record_in_the_middle()
    res = compact_output(log, threshold_chars=1500, min_input_chars=0, artifacts_dir=tmp_path)
    if not res.was_compacted:
        assert res.text == log
        return
    emitted = res.text
    assert DECISIVE in emitted or ("retrieve" in emitted or "artifact" in emitted), (
        f"strategy {res.strategy} emitted neither the decisive record nor a recovery route")


def test_the_events_candidate_keeps_the_decisive_value(tmp_path):
    """The renderer that states the facts must not lose the one fact the task depends on."""
    log = _log_with_a_decisive_record_in_the_middle()
    cands = dict(diagnostics.candidates(log))
    assert DECISIVE in cands["diagnostics-events"], "the event renderer dropped the decisive record"
    ok, reason = diagnostics.facts_preserved(log, cands["diagnostics-events"])
    assert ok, f"the event renderer failed its own preservation check: {reason}"


def test_the_indexed_candidate_is_never_the_only_option():
    """Native must remain available beside the index, so a rejected index cannot leave the caller with nothing."""
    log = _log_with_a_decisive_record_in_the_middle()
    names = [n for n, _ in diagnostics.candidates(log)]
    assert "native" in names
