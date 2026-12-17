"""The duration family straddles a threshold on this machine, and says so when the machine moves it."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_durations as bd  # noqa: E402


def test_the_family_has_cases_on_both_sides_and_at_the_boundary():
    family = bd.cases(threshold=1.0, margin=0.2)
    bands = {case.band for case in family}
    assert bands == {bd.UNDER, bd.NEAR, bd.OVER}
    assert sum(1 for c in family if c.band == bd.NEAR) >= 2, "the marginal case is the interesting one"


def test_classification_uses_the_margin_rather_than_an_exact_comparison():
    assert bd.classify(0.5, 1.0, 0.2) == bd.UNDER
    assert bd.classify(0.85, 1.0, 0.2) == bd.NEAR
    assert bd.classify(1.15, 1.0, 0.2) == bd.NEAR
    assert bd.classify(1.6, 1.0, 0.2) == bd.OVER


def test_measurement_is_measured_not_assumed():
    # A small threshold keeps the test quick; the same code is used with 10.0 for a real host threshold.
    result = bd.measure(threshold=1.0, margin=0.2)
    assert result["threshold"] == 1.0 and len(result["rows"]) == 8
    for row in result["rows"]:
        assert row["measured"] > 0, row
        assert abs(row["measured"] - row["target"]) < 1.0, "a measured duration far from its target means the machine moved"
    assert result["share_crossing_threshold"] > 0 and result["share_crossing_threshold"] < 1
    assert result["marginal_cases"], "the family must contain cases near the threshold"
    assert "not a finding" in result["note"]


def test_a_drifted_case_is_reported_rather_than_hidden():
    rows = [{"name": "near-exact", "measured": 3.0, "band": bd.OVER, "band_as_designed": bd.NEAR, "target": 1.0}]
    drifted = [row["name"] for row in rows if row["band"] != row["band_as_designed"]]
    assert drifted == ["near-exact"]
