"""Fifth directive, section 2: the calibration corpus and the error measures, tested on a counter whose answers are known.

The corpus tests hold coverage and split discipline. The metric tests use a synthetic counter so the arithmetic is
checked against values that were worked out by hand rather than against the estimator under test.
"""

from __future__ import annotations

import os

import json
import subprocess
import sys
from pathlib import Path

import pytest

from hookbrake import calibration
from hookbrake.tokenizers import provider_for

REPO = Path(__file__).resolve().parents[1]


def test_the_corpus_covers_every_class_the_directive_names():
    samples = calibration.corpus()
    present = {s.cls for s in samples}
    missing = [c for c in calibration.REQUIRED_CLASSES if c not in present]
    assert not missing, missing


def test_the_corpus_is_much_larger_than_the_sixteen_sample_experiment():
    samples = calibration.corpus()
    assert len(samples) >= 70, len(samples)
    assert len({s.family for s in samples}) >= 30


def test_the_corpus_is_deterministic():
    first = [(s.family, s.cls, s.text, s.candidate) for s in calibration.corpus()]
    second = [(s.family, s.cls, s.text, s.candidate) for s in calibration.corpus()]
    assert first == second


def test_no_near_duplicate_family_straddles_the_split():
    cal, held = calibration.split(calibration.corpus())
    assert cal and held, "both sides must be populated"
    assert not ({s.family for s in cal} & {s.family for s in held})


def test_the_split_is_not_a_token_gesture():
    """Each side has to carry a real share of the corpus, or a 'held-out' number means nothing."""
    cal, held = calibration.split(calibration.corpus())
    assert len(held) >= 10, len(held)
    assert len(cal) > len(held)


# ------------------------------------------------------------------ metrics, on a counter with known answers

def _word_counter(text: str) -> int:
    return len(text.split())


def test_signed_and_absolute_error_are_measured_not_asserted():
    samples = [calibration.Sample("f1", "prose_en", "alpha beta gamma delta epsilon")]
    report = calibration.measure(_word_counter, samples)
    exact = 5
    guess = calibration.estimate_expected(samples[0].text)
    assert report.overall.count == 1
    assert report.overall.signed_mean == pytest.approx(guess - exact)
    assert report.overall.mean_abs == pytest.approx(abs(guess - exact))
    assert report.overall.worst_sample == "f1"


def test_percentiles_are_values_that_actually_occurred():
    values = [float(i) for i in range(1, 101)]
    assert calibration._pct(values, 0.90) in values
    assert calibration._pct(values, 0.99) in values
    assert calibration._pct(values, 0.90) >= calibration._pct(values, 0.50)


def test_candidate_comparison_error_measures_the_difference_not_the_totals():
    """The optimiser decides on a difference, so the report has to measure a difference."""
    text = '{"a": 1, "b": [1, 2, 3]}'
    smaller = '{"a":1,"b":[1,2,3]}'
    samples = [calibration.Sample("json-minify", "json", text, smaller)]
    report = calibration.measure(_word_counter, samples)
    assert report.candidate is not None
    exact_delta = _word_counter(smaller) - _word_counter(text)
    guess_delta = (calibration.estimate_expected(smaller) - calibration.estimate_expected(text))
    assert report.candidate.count == 1
    assert report.candidate.signed_mean == pytest.approx(guess_delta - exact_delta)


def test_a_missing_counter_is_reported_as_unmeasured_not_zero():
    report = calibration.measure(lambda text: 0, calibration.corpus()[:3])
    assert report.overall is not None
    assert report.overall.count == 0, "a zero count must not be treated as an exact measurement"


def test_a_class_with_no_samples_is_named_in_the_notes():
    report = calibration.measure(_word_counter, [calibration.Sample("f1", "prose_en", "alpha beta")])
    assert any("no measured sample" in note for note in report.notes)


# ------------------------------------------------------------------ provider identity

def test_identity_records_the_package_encoding_and_version_when_a_counter_exists():
    provider = provider_for("gpt-4o")
    if not (provider.available and provider.exact):
        pytest.skip("no local o200k encoding available in this environment")
    ident = calibration.provider_identity("gpt-4o")
    assert ident["family"] == "o200k_base"
    assert ident["encoding"] == "o200k_base"
    assert ident["package"] == "tiktoken"
    assert ident["package_version"] and ident["package_version"] != "unknown"


def test_a_provider_without_a_local_counter_is_not_given_another_providers_numbers():
    ident = calibration.provider_identity("claude-sonnet-4")
    assert ident["family"] == "claude-local"
    assert ident["exact_for_payload"] == "false"
    assert "encoding" not in ident, "no encoding may be recorded for a family with no local counter"


def test_the_default_install_stays_standard_library_only():
    """Importing the calibration module must not pull in an optional tokenizer package."""
    code = ("import sys; import hookbrake.calibration; "
            "print('tiktoken' in sys.modules, 'transformers' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(REPO), capture_output=True, text=True,
                         # The real environment, with only PYTHONPATH overridden: a POSIX-shaped stub has no
                         # SYSTEMROOT or TEMP on Windows, and a child Python cannot start there.
                         env={**os.environ, "PYTHONPATH": str(REPO / "src")})
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False False"


# ------------------------------------------------------------------ the tool

def test_the_tool_refuses_to_report_an_unmeasured_model(tmp_path):
    out = subprocess.run([sys.executable, str(REPO / "tools" / "calibrate_tokenizer_error.py"),
                          "--model", "claude-sonnet-4"], capture_output=True, text=True)
    assert out.returncode == 2
    assert "unmeasured" in out.stderr
    assert "0.0%" not in out.stderr


def test_the_tool_reports_json_for_a_model_with_a_counter():
    provider = provider_for("gpt-4o")
    if not (provider.available and provider.exact):
        pytest.skip("no local o200k encoding available in this environment")
    out = subprocess.run([sys.executable, str(REPO / "tools" / "calibrate_tokenizer_error.py"),
                          "--model", "gpt-4o", "--side", "heldout", "--json"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    payload = json.loads(out.stdout)
    assert payload["side"] == "heldout"
    assert payload["identity"]["encoding"] == "o200k_base"
    assert payload["overall"]["count"] > 0
    assert payload["candidate"]["count"] > 0
