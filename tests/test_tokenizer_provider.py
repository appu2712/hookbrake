"""Fourth directive, section 3: the optional tokenizer provider seam.

No tokenizer package is installed in this environment, and that is the case worth testing first: the default
installation must work, unsupported models must say why, and nothing may fetch assets or call a service. The exact
path is exercised through an injected counter, so the wiring is proved without a dependency.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import candidate as cand  # noqa: E402
from hookbrake import tokenizers as tk  # noqa: E402
from hookbrake import tokens  # noqa: E402


def test_an_unmapped_model_is_unsupported_and_says_so():
    p = tk.provider_for("some-unknown-model-9")
    assert not p.available and not p.exact
    assert "unsupported model" in p.reason
    assert tk.count_exact("hello", "some-unknown-model-9") is None


def test_a_mapped_model_reports_availability_honestly():
    """With the optional extra installed the count is exact; without it the reason says why. Both are valid."""
    p = tk.provider_for("gpt-4o")
    assert p.family == "o200k_base"
    if p.available:
        assert p.exact and p.counter is not None
        assert tk.count_exact("hello world", "gpt-4o") == 2
    else:
        assert "not installed" in p.reason
        assert tk.count_exact("hello world", "gpt-4o") is None


def test_claude_and_gemini_map_but_never_claim_an_exact_payload_contract():
    for model in ("claude-sonnet-4", "gemini-2.5-pro"):
        p = tk.provider_for(model)
        assert not p.exact, f"{model} must not claim an exact payload contract"
        assert tk.count_exact("hello", model) is None


def test_loading_never_touches_the_network(monkeypatch):
    """The seam imports a local package or returns a reason. Nothing else."""
    calls = []

    def _forbidden(*a, **k):
        calls.append((a, k))
        raise AssertionError("the tokenizer seam attempted network access")

    monkeypatch.setattr("socket.socket.connect", _forbidden, raising=False)
    tk.provider_for("gpt-4o")
    tk.calibrate("gpt-4o")
    assert calls == []


def test_calibration_reports_unavailable_rather_than_zero_error():
    rows = tk.calibrate("gpt-4o")
    assert {r.fixture for r in rows} == set(tk.FIXTURES)
    if tk.count_exact("x", "gpt-4o") is None:
        for row in rows:
            assert row.exact is None and row.error_ratio is None
            assert "no exact counter" in row.note
        assert "exact unavailable" in tk.calibration_summary("gpt-4o")
    else:
        for row in rows:
            assert row.exact is not None and row.error_ratio is not None
        assert "exact" in tk.calibration_summary("gpt-4o")


def test_an_injected_counter_drives_exact_estimates_and_admission(monkeypatch):
    """With a counter present, exact counts decide and the record says `exact-local`."""
    counter = lambda text: max(1, len(text) // 8)  # a stand-in tokenizer with a different ratio from the heuristic
    monkeypatch.setattr(tk, "count_exact", lambda text, model: 0 if not text else counter(text))

    est = tokens.exact_estimate("x" * 800, "gpt-4o")
    assert est is not None and est.coverage == "exact-local"
    assert (est.expected, est.lower, est.upper) == (100, 100, 100)

    doc = "".join('{"id": %d, "name": "row %d"}\n' % (i, i) for i in range(60))
    smaller = doc[: len(doc) // 2]
    sel = cand.select(doc, [cand.Candidate("half", smaller, len(smaller))], model="gpt-4o")
    assert sel.name == "half"
    assert sel.record["admission_basis"] == "exact-local"
    assert sel.record["est_tokens"] == counter(doc) - counter(smaller)


def test_exact_counts_can_reject_a_candidate_the_heuristic_would_admit(monkeypatch):
    """The two authorities disagree in both directions; when an exact counter exists it decides."""
    monkeypatch.setattr(tk, "count_exact", lambda text, model: 0 if not text else len(text))  # 1 token per char
    base = "abcdefghij" * 10
    longer_but_fewer_tokens = "a" * 90
    assert len(longer_but_fewer_tokens) < len(base)
    sel = cand.select(base, [cand.Candidate("odd", longer_but_fewer_tokens, len(longer_but_fewer_tokens))],
                      model="gpt-4o")
    assert sel.name == "odd"
    assert sel.record["admission_basis"] == "exact-local"

    same = cand.select(base, [cand.Candidate("same", base, len(base))], model="gpt-4o")
    assert same.name == "baseline"


def test_the_heuristic_remains_the_default_without_a_model(monkeypatch):
    monkeypatch.setattr(tk, "count_exact", lambda text, model: 1)  # would admit almost anything
    log = "".join("tests/test_mod.py::%d FAILED\nE   assert %d == %d\n" % (i, i, i + 1) for i in range(200))
    digest = "".join("tests/test_mod.py::%d FAILED\n" % i for i in range(200))
    sel = cand.select(log, [cand.Candidate("digest", digest, len(digest))], same_class_ok=True)
    assert sel.record["admission_basis"] == "token-point-estimate"
