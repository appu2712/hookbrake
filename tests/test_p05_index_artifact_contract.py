"""P05: an index candidate is admissible on evidence, not on trust.

The index points at detail it does not carry, so it may only replace the output when the header's count matches what it
lists and what the original contains, every entry names something real, and an artifact holding the original is there
to serve the detail. Without all three it is a pointer to nothing and must be refused.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import diagnostics  # noqa: E402


def _log(n: int = 8) -> str:
    lines = [f"src/mod{i}.c:{10 + i}:5: warning: unused variable 'tmp{i}' [-Wunused-variable]" for i in range(n)]
    lines.insert(n // 2, "src/core/parser.c:412:9: error: 'cfg->retry_limit' undeclared")
    return "\n".join(lines) + "\n"


def test_the_index_is_refused_without_an_artifact():
    log = _log()
    index = dict(diagnostics.candidates(log))["diagnostics-indexed"]
    ok, reason = diagnostics.facts_preserved(log, index)
    assert ok is False
    assert "artifact" in reason, reason


def test_the_index_is_admitted_when_the_artifact_holds_the_original():
    log = _log()
    index = dict(diagnostics.candidates(log))["diagnostics-indexed"]
    ok, reason = diagnostics.facts_preserved(log, index, artifact_text=log)
    assert ok is True, reason
    assert "retrievable" in reason


def test_the_index_is_refused_when_the_artifact_does_not_match():
    log = _log()
    index = dict(diagnostics.candidates(log))["diagnostics-indexed"]
    ok, reason = diagnostics.facts_preserved(log, index, artifact_text="something else entirely")
    assert ok is False
    assert "does not hold the original" in reason


def test_an_index_that_names_something_absent_is_refused():
    log = _log()
    index = dict(diagnostics.candidates(log))["diagnostics-indexed"]
    tampered = index.replace("src/core/parser.c:412:9", "src/ghost.c:1:1")
    ok, reason = diagnostics.facts_preserved(log, tampered, artifact_text=log)
    assert ok is False
    assert "does not contain" in reason


def test_an_index_whose_count_lies_is_refused():
    log = _log()
    index = dict(diagnostics.candidates(log))["diagnostics-indexed"]
    tampered = index.replace("index of 9 events", "index of 12 events", 1)
    ok, reason = diagnostics.facts_preserved(log, tampered, artifact_text=log)
    assert ok is False
    assert "claims 12" in reason


def test_a_dropped_entry_is_refused():
    log = _log()
    index = dict(diagnostics.candidates(log))["diagnostics-indexed"]
    lines = index.splitlines()
    tampered = "\n".join(lines[:-1])  # one entry short, header unchanged
    ok, reason = diagnostics.facts_preserved(log, tampered, artifact_text=log)
    assert ok is False
