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


def test_go_build_diagnostics_are_extracted_and_go_compression_returns(tmp_path):
    """The cohort 5 root cause, fixed at the parser: `go build` prints `path:line:col: message` with no severity word,
    the Go parser claimed the output on its test lines and ignored the build lines, and the gate then refused every
    payload that dropped them. Both halves are asserted here: the events, and the compression that follows when the
    output is verbose enough for a render to be smaller than the original."""
    from hookbrake import candidate as cand
    from hookbrake import compactor
    from hookbrake.parsers import parse

    cohort = (ROOT / "tests" / "fixtures" / "holdout5" / "go_test_failures.txt").read_text(encoding="utf-8")
    result = parse(cohort)
    kinds = [e.kind for e in result.events]
    assert kinds.count("compile_error") == 45, kinds
    assert "package_failure" in kinds, "the package-level execution outcome is extracted, not just the failing tests"

    noise = "".join(f"=== RUN   TestCase{i:03d}\n--- PASS: TestCase{i:03d} (0.00s)\n" for i in range(400))
    text = noise + ("cmd/report/main.go:42:3: unused variable total\n"
                    "cmd/report/main.go:57:9: undefined: Summarize\n"
                    "FAIL\texample.com/report\t0.31s\n")
    comp = compactor.compact_output(text, threshold_chars=2000, artifacts_dir=tmp_path, min_input_chars=1,
                                    pointer_mode="handle")
    items = cand.diagnostics_candidates(text, artifact_path=str(comp.artifact_path), handle=comp.handle)
    assert [i.name for i in items] == ["diagnostics-events"], "Go output with build errors now compresses"
    from hookbrake import completeness as cp
    assert cp.assess(text, items[0].payload).status == cp.COMPLETE
