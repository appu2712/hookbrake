"""Correction 8: the two surfaces stay independent, and an unobserved capability is BLOCKED rather than negative."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import surfaces  # noqa: E402
from hookbrake.pilot import Blocked  # noqa: E402


def native():
    return surfaces.Surface(surfaces.NATIVE, "antigravity", "native-tools", True, True, True, "session init + a shell call")


def mediated():
    return surfaces.Surface(surfaces.MEDIATED, "antigravity", "mcp", False, False, True, "init lists only MCP tools")


def test_a_finding_cannot_be_attached_to_a_surface_it_was_not_measured_on():
    finding = surfaces.Finding(native(), "a chained shell call answered in one round trip")
    assert finding.surface.name == surfaces.NATIVE
    # There is no API that moves it: the only way to get a mediated finding is to measure on a mediated surface.
    assert not hasattr(surfaces, "relabel")
    assert surfaces.implies(native(), mediated()) is False


def test_an_unobserved_capability_produces_blocked_not_a_negative_result():
    unknown = surfaces.Surface(surfaces.NATIVE, "antigravity", "unknown", True, True, False)
    with pytest.raises(Blocked):
        surfaces.Finding(unknown, "the shell path is slower")
    with pytest.raises(Blocked):
        surfaces.Finding(unknown, "no saving was possible")


def test_findings_are_never_pooled_across_surfaces():
    a = surfaces.Finding(native(), "one call")
    b = surfaces.Finding(mediated(), "one call")
    with pytest.raises(Blocked):
        surfaces.pool([a, b])
    with pytest.raises(Blocked):
        surfaces.compare(a, b)


def test_pooling_within_one_surface_is_allowed_and_carries_the_surface():
    pooled = surfaces.pool([surfaces.Finding(native(), "one call"), surfaces.Finding(native(), "two calls")])
    assert pooled["surface"] == surfaces.NATIVE and pooled["n"] == 2


def test_the_surface_is_read_from_the_host_rather_than_assumed():
    events = [json.loads(line) for line in [
        '{"event": "init", "init": {"tools": ["ask_custom_permission", "ask_permission"]}}',
        '{"event": "result", "result": {"status": "SUCCESS"}}']]
    surface = surfaces.observed_from_init(events, "antigravity")
    assert surface.name == surfaces.MEDIATED
    assert surface.has_shell is False
    assert surface.verified is True and "ask_custom_permission" in surface.evidence


def test_a_host_that_does_offer_a_shell_is_described_as_native():
    events = [{"event": "init", "init": {"tools": ["shell", "read_file"]}}]
    surface = surfaces.observed_from_init(events, "some-host")
    assert surface.name == surfaces.NATIVE and surface.has_shell is True
