"""P12: the feature matrix, the config inventory and the threat model are checked against the code."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import configui  # noqa: E402

FEATURE_DOC = ROOT / "docs" / "audit" / "p12-feature-matrix.md"
THREAT_DOC = ROOT / "docs" / "audit" / "p12-threat-model.md"

FEATURES = [
    "caps", "package", "latency", "style", "injection", "log", "firewall-ext", "reasoning", "project-report",
    "mcp-cost", "mcp-vet", "secret-scan", "budget", "ratelimit", "shapes", "protected-paths",
]


def test_every_feature_has_a_row():
    text = FEATURE_DOC.read_text(encoding='utf-8')
    missing = [f for f in FEATURES if f"`{f}`" not in text]
    assert not missing, f"features with no matrix row: {missing}"


def test_every_config_key_has_a_row():
    text = FEATURE_DOC.read_text(encoding='utf-8')
    missing = [k for k in configui.known_keys() if f"`{k}`" not in text]
    assert not missing, f"config keys with no inventory row: {missing}"


def test_the_matrix_states_that_a_match_is_not_coverage():
    text = FEATURE_DOC.read_text(encoding='utf-8')
    assert "not proof of coverage" in text, "the matrix must not read as a coverage claim"


def test_the_threat_model_has_a_row_per_control_and_names_its_tests():
    text = THREAT_DOC.read_text(encoding='utf-8')
    rows = [line for line in text.splitlines() if line.startswith("| ") and "| ---" not in line]
    assert len(rows) >= 18, f"the threat model has only {len(rows)} rows"
    for needle in ("Command firewall", "Redactor", "Artifact store", "Retrieval bounds", "MCP server"):
        assert needle in text, f"control missing from the threat model: {needle}"
    assert text.count("test_") > 15, "rows must name the tests that hold them"


def test_the_threat_model_states_what_it_does_not_claim():
    text = THREAT_DOC.read_text(encoding='utf-8')
    assert "does not claim" in text
    assert "live host" in text
