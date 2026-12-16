"""Item 1: the per-parser audit is generated, consistent, and cannot go stale without the suite saying so."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from hookbrake import completeness as cp          # noqa: E402
from hookbrake.parsers import PARSERS             # noqa: E402

import build_item1_audit as audit                 # noqa: E402


def test_every_parser_has_a_contract_and_every_contract_has_a_parser():
    """The table used to be keyed by hand-written labels ('go', 'tsc', 'python-traceback') that matched no parser
    name, so nothing could check it. Keyed by the registry's own names, it is checkable, and this is the check."""
    registry = {p.name for p in PARSERS}
    assert set(cp.CONTRACTS) == registry, (sorted(set(cp.CONTRACTS) - registry), sorted(registry - set(cp.CONTRACTS)))


def test_no_parser_claims_a_class_the_gate_cannot_see():
    unverifiable = {name: [c for c in classes if c not in {n for n, _ in cp.SHAPES}]
                    for name, classes in cp.CONTRACTS.items()}
    assert not {k: v for k, v in unverifiable.items() if v}, unverifiable


def test_every_parser_has_its_own_sample():
    missing = [p.name for p in PARSERS if not (audit.SAMPLES / f"{p.name}.txt").exists()]
    assert not missing, f"no sample for {missing}: an unevidenced claim is not coverage"


def test_the_committed_audit_document_matches_a_fresh_generation():
    committed = audit.DOC.read_text(encoding="utf-8")
    assert committed == audit.render(), (
        "docs/audit/item1-parser-audit.md is stale: run `python tools/build_item1_audit.py --write`")


def test_the_six_classes_from_item_6_are_recorded_as_unclaimed():
    """They are gate-visible and no parser extracts them. That is the finding, so it is asserted rather than left to
    drift: if a parser starts claiming one, this test fails and the audit document gets regenerated with the news."""
    for cls in audit.NEW_CLASSES:
        claimants = [name for name, classes in cp.CONTRACTS.items() if cls in classes]
        assert claimants == [], f"{cls} is now claimed by {claimants}: regenerate the audit document"
