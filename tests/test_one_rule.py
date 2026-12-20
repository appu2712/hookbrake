"""One rule, one place: the four duplicate-logic repairs, each with the test that keeps it repaired.

These are not feature tests. Each one fails if a rule that exists in two copies starts disagreeing again: the location
check, the character-per-token constant, the diagnostic shape list, and "which file does this handle name".
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from hookbrake import artifacts, completeness, coverage, retrieval, units

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


# --- the per-location rule ----------------------------------------------------------------------------------------

def test_a_render_that_drops_one_location_while_keeping_another_is_refused():
    """The defect cohort 7 found: keeping five of seven locations passed, because only "none survived" was a loss."""
    original = (
        '  File "/work/svc/app/calc.py", line 12, in divide\n'
        "tests/test_calc.py:31: ValueError\n"
        "FAILED tests/test_calc.py::test_divide_zero - ValueError: bad input\n"
    )
    kept_one = '  File "/work/svc/app/calc.py", line 12, in divide\n'
    cov = coverage.extraction_coverage(original, kept_one)
    assert not cov.ok, "a render keeping one location and dropping two must be refused"
    assert "location" in cov.reason


def test_a_render_that_states_its_omission_covers_dropped_locations():
    original = "tests/test_calc.py:31: ValueError\nFAILED tests/test_calc.py::test_divide_zero - ValueError\n"
    cov = coverage.extraction_coverage(original, "[hookbrake] 3 facts left out; retrieve hb-abc123 to see them\n")
    assert cov.ok, cov.reason


def test_a_traceback_frame_is_judged_by_its_path_and_line_not_its_spelling():
    """A frame written `File "x.py", line 12` and the same place written `x.py:12` are the same place."""
    original = '  File "/work/svc/app/calc.py", line 12, in divide\n    return a / b\n'
    assert coverage.extraction_coverage(original, original).ok
    assert coverage.extraction_coverage(original, "  File \"/work/svc/app/calc.py\", line 12, in divide\n").ok
    assert not coverage.extraction_coverage(original, "  File \"/work/svc/app/other.py\", line 12, in divide\n").ok


@pytest.mark.parametrize("fixture", sorted(str(p.relative_to(FIXTURES)) for p in FIXTURES.glob("holdout*/*.txt")))
def test_every_cohort_fixture_passes_against_itself(fixture):
    """The calibration that keeps the rule honest: an identity render is never a loss, on every file we ever scored."""
    text = (FIXTURES / fixture).read_text(encoding='utf-8')
    cov = coverage.extraction_coverage(text, text)
    assert cov.ok, f"{fixture}: {cov.reason}"


# --- one shape list ----------------------------------------------------------------------------------------------

def test_completeness_and_coverage_share_one_shape_list():
    assert completeness.SHAPES is coverage.SHAPES


def test_a_shape_only_completeness_held_is_a_location_in_the_loss_definition():
    """A jvm frame and a make target were recognisable only by completeness; the shared rule now defends their place."""
    text = "    at com.example.Foo.bar(Foo.java:42)\nmake: *** [Makefile:12: test] Error 1\n"
    locs = coverage._shape_locations(text)
    assert any("Foo.java:42" in loc for loc in locs), locs
    assert any("Makefile:12" in loc for loc in locs), locs
    assert not coverage.extraction_coverage(text, "3 failures, see the log\n").ok


# --- one constant ------------------------------------------------------------------------------------------------

def test_one_constant():
    """A second definition of CHARS_PER_TOKEN anywhere in the package fails this test."""
    offenders = []
    for path in sorted((ROOT / "src" / "hookbrake").glob("*.py")):
        if path.name == "units.py":
            continue
        for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if re.match(r"\s*CHARS_PER_TOKEN\s*(?::[^=]+)?=", line):
                offenders.append(f"{path.name}:{n}: {line.strip()}")
    assert not offenders, "CHARS_PER_TOKEN defined outside units.py: " + "; ".join(offenders)


def test_the_rounding_helpers_are_named_not_implied():
    assert units.CHARS_PER_TOKEN == 4
    assert units.tokens_floor(9) == 2 and units.tokens_ceil(9) == 3 and units.tokens_estimate(9) == 2.25
    assert units.tokens_floor(8) == units.tokens_ceil(8) == 2


# --- one handle rule ---------------------------------------------------------------------------------------------

def test_the_reader_and_the_index_agree_on_which_file_a_handle_names(tmp_path):
    store = tmp_path / "store"
    store.mkdir()
    text = "FAILED tests/test_calc.py::test_divide_zero - ValueError\n"
    hexid = artifacts.content_hash(text)[:16]
    path = store / f"{hexid}.log"
    path.write_text(text)
    artifacts.index_artifact(store, "hb-" + hexid, path, text)

    spellings = ["hb-" + hexid, hexid, "hb-" + hexid.upper(), "HB-" + hexid + ".LOG", "  hb-" + hexid + "  "]
    for spelling in spellings:
        m = artifacts.meta(store, spelling)
        assert m is not None, f"index does not resolve {spelling!r}"
        assert retrieval.canonical_handle(spelling) == m.handle == "hb-" + hexid
        assert retrieval.resolve(spelling, [store]) == path


def test_a_handle_that_is_not_a_handle_is_refused_by_the_one_rule():
    for bad in ["", "not-a-handle", "hb-xyz", "hb-", "../../etc/passwd"]:
        with pytest.raises(retrieval.HandleError):
            retrieval.canonical_handle(bad)


def test_the_foreign_checkout_guard_does_not_fire_on_a_plain_install(tmp_path):
    """The guard caught an editable install into another checkout. It must not catch a plain install, which is CI."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("hb_conftest", Path(__file__).parent / "conftest.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    root = tmp_path / "checkout"
    root.mkdir()
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    site = tmp_path / "site-packages"
    site.mkdir()

    assert module._foreign_checkout(site / "hookbrake" / "__init__.py", root) is False, "a plain install is not foreign"
    assert module._foreign_checkout(other / "src" / "hookbrake" / "__init__.py", root) is True, "another checkout is"


def test_the_oracle_decides_which_check_applies_and_the_generator_does_not():
    """An index is verified as an index by `invariants`, from the candidate's own text.

    The detector used to live in `diagnostics`, beside the renderer: the check was independent but the choice of which
    check applied was made by the code that built the payload. One place now, and it is the oracle.
    """
    from hookbrake import diagnostics, invariants

    assert invariants.index_entries("index of 2 events\n1. fail a @x.py:1\n2. fail b @y.py:2") == (2, ["fail a @x.py:1", "fail b @y.py:2"])
    assert invariants.index_entries("tests/t.py:1: error: x") is None

    # The oracle routes: an index payload is checked as an index, and a bad one is refused for the index reason.
    ok, reason, checks = invariants.diagnostic_invariants("tests/t.py:1: error: x", "index of 9 events\n1. fail a @x.py:1")
    assert not ok and checks[0].name == "index-verifiable", reason

    # The generator's own verifier carries no routing of its own: it asks the oracle.
    source = (ROOT / "src" / "hookbrake" / "diagnostics.py").read_text(encoding='utf-8')
    body = source.split("def facts_preserved(")[1].split("\ndef ")[0]
    assert "_index_entries(rendered)" not in body, "diagnostics is choosing which check applies again"
    assert "diagnostic_invariants(" in body
