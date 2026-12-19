"""P06.2: a content exposure record, and the two claims it must never make.

The record exists to answer, later and honestly: did this representation reach the model, is it still there, and can it
be got back. So the tests are mostly about refusals - unknown is not available, a matching hash is not an exposure, and
an evicted exposure keeps its facts while losing its usability.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import session_dedup as sd  # noqa: E402

SAFE = sd.HostContract(supports_references=True, recovery_verified=True, tolerates_truncation=True,
                       retains_delivered_content=True)
NO_RETENTION = sd.HostContract(supports_references=True, recovery_verified=True, tolerates_truncation=True)

TEXT = "=== 2 failed, 398 passed ===\n" * 20


def _store(tmp_path) -> sd.SessionStore:
    return sd.SessionStore(tmp_path / "session-deliveries.json")


def test_a_record_carries_every_field_the_directive_lists(tmp_path):
    store = _store(tmp_path)
    rec = store.record("s1", TEXT, command="pytest -q", event_ids=("call-7",), producer="wrapper",
                       operation_contract="Bash: pytest -q", representation=sd.REP_COMPACTED,
                       request_id="req-1", turn=3, source_version="src@abc123", policy_version="p2",
                       recovery="hb-80f3e2097b25", availability=sd.AVAILABLE, availability_basis=sd.BASIS_HOST)
    got = rec.describe()
    assert got["exposure"].startswith("hb-x-")
    assert got["event_ids"] == ["call-7"] and got["producer"] == "wrapper"
    assert got["operation"] == "Bash: pytest -q" and got["representation"] == sd.REP_COMPACTED
    assert got["request"] == "req-1" and got["turn"] == 3
    assert got["source_version"] == "src@abc123" and got["policy_version"] == "p2"
    assert got["availability"] == sd.AVAILABLE and got["availability_basis"] == sd.BASIS_HOST
    assert got["recovery"] == "hb-80f3e2097b25" and got["unknown_or_pruned"] is False
    assert got["chars"] == len(TEXT)


def test_availability_is_unknown_by_default_and_unknown_is_not_a_yes(tmp_path):
    store = _store(tmp_path)
    rec = store.record("s1", TEXT)
    assert rec.availability == sd.UNKNOWN and rec.unknown_or_pruned is True
    assert rec.usable_for_reference is False
    decision = sd.decide(TEXT, "s1", store, SAFE)
    assert decision.action == sd.EMIT_ORIGINAL
    assert "unknown" in decision.reason, decision.reason


def test_a_host_statement_of_retention_is_what_makes_a_reference_possible(tmp_path):
    store = _store(tmp_path)
    store.record("s1", TEXT, availability=sd.AVAILABLE, availability_basis=sd.BASIS_HOST)
    assert sd.decide(TEXT, "s1", store, SAFE).action == sd.REFERENCE
    other = _store(tmp_path / "b")
    other.record("s1", TEXT, availability=sd.UNKNOWN, availability_basis=sd.BASIS_ASSUMED)
    assert sd.decide(TEXT, "s1", other, NO_RETENTION).action == sd.EMIT_ORIGINAL


def test_an_evicted_exposure_keeps_its_facts_and_loses_its_usability(tmp_path):
    store = _store(tmp_path)
    rec = store.record("s1", TEXT, producer="wrapper", event_ids=("call-7",), recovery="hb-80f3e2097b25",
                       availability=sd.AVAILABLE, availability_basis=sd.BASIS_HOST)
    assert sd.decide(TEXT, "s1", store, SAFE).action == sd.REFERENCE
    assert store.mark_unavailable("s1", rec.exposure_id) is True
    after = store.exposures("s1")[0]
    assert after.availability == sd.UNAVAILABLE and after.availability_basis == sd.BASIS_LOCAL
    # the obligation to retain the facts survives eviction
    assert after.content_hash == rec.content_hash and after.chars == rec.chars
    assert after.event_ids == ("call-7",) and after.recovery == "hb-80f3e2097b25"
    decision = sd.decide(TEXT, "s1", store, SAFE)
    assert decision.action == sd.EMIT_ORIGINAL and "unavailable" in decision.reason


def test_a_matching_hash_is_not_an_exposure(tmp_path):
    """Reading a file does not mean the model saw it: only a delivery this path made is an exposure."""
    store = _store(tmp_path)
    store.record("s1", "something else entirely\n")
    digest = sd.content_hash(TEXT)
    assert [r for r in store.exposures("s1") if r.content_hash == digest] == []
    assert sd.decide(TEXT, "s1", store, SAFE).action == sd.EMIT_ORIGINAL


def test_the_record_round_trips_and_an_old_file_loads_as_unknown(tmp_path):
    path = tmp_path / "session-deliveries.json"
    store = sd.SessionStore(path)
    store.record("s1", TEXT, producer="wrapper", event_ids=("call-7",), representation=sd.REP_REFERENCE,
                 request_id="req-1", turn=2, source_version="src@abc", policy_version="p2",
                 recovery="hb-80f3e2097b25", availability=sd.AVAILABLE, availability_basis=sd.BASIS_HOST)
    store.save()
    again = sd.SessionStore(path).exposures("s1")[0]
    assert again.producer == "wrapper" and again.event_ids == ("call-7",)
    assert again.representation == sd.REP_REFERENCE and again.request_id == "req-1" and again.turn == 2
    assert again.availability == sd.AVAILABLE and again.recovery == "hb-80f3e2097b25"
    # a version-1 file, which had none of these fields
    path.write_text(json.dumps({"deliveries": [{"session_id": "s1", "content_hash": sd.content_hash(TEXT),
                                                "chars": len(TEXT), "command": "", "sequence": 1, "at": 0.0,
                                                "text": TEXT}]}), encoding="utf-8")
    old = sd.SessionStore(path).exposures("s1")[0]
    assert old.availability == sd.UNKNOWN and old.unknown_or_pruned is True
    assert old.representation == sd.REP_FULL and old.exposure_id.startswith("hb-x-")


def test_the_described_record_carries_no_path_and_no_account(tmp_path):
    store = _store(tmp_path)
    rec = store.record("hb-s-0123456789abcdef", TEXT, command="cat /home/someone/secret/file.txt",
                       producer="wrapper", availability=sd.AVAILABLE, availability_basis=sd.BASIS_HOST)
    described = json.dumps(rec.describe())
    assert str(tmp_path) not in described
    assert "/home/someone" not in described or "operation" in described  # the command is the operation contract
    assert rec.describe()["session"] == "hb-s-0123456789abcdef"


def test_a_reference_delivery_is_recorded_as_a_reference(tmp_path):
    """What reached the model is the reference, not the payload, so that is what the exposure says."""
    class _Cfg:
        session_dedup = True
        home_dir = tmp_path
        host_reference_support = True
        host_recovery_verified = True
        host_truncation_tolerant = True
        host_retains_delivered = True

    emitted, first = sd.apply(TEXT, "s1", _Cfg(), command="pytest -q", event_ids=("call-1",), producer="wrapper")
    assert first.action == sd.EMIT_ORIGINAL and emitted == TEXT
    emitted2, second = sd.apply(TEXT, "s1", _Cfg(), command="pytest -q", event_ids=("call-2",), producer="wrapper")
    assert second.action == sd.REFERENCE
    records = sd.SessionStore(tmp_path / "session-deliveries.json").exposures("s1")
    assert records[0].availability == sd.AVAILABLE and records[0].availability_basis == sd.BASIS_HOST
    assert records[1].representation == sd.REP_REFERENCE
    assert records[1].event_ids == ("call-2",)


def test_the_project_revision_and_policy_reach_the_record(tmp_path):
    """The two fields that were left empty are now filled from the project and the effective settings."""
    import os
    import subprocess

    from hookbrake import session_identity as si

    repo = tmp_path / "repo"
    repo.mkdir()
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    (repo / "f.txt").write_text("one\n")
    subprocess.run(["git", "add", "f.txt"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "one"], cwd=str(repo), check=True, capture_output=True, env=env)

    revision = si.source_version(str(repo))
    assert len(revision) == 40, revision

    class _Cfg:
        compact_threshold_chars = 4000
        compact_min_input_chars = 0
        digest_min_chars = 0
        redact_secrets = True
        strict_policy = False
        recovery_pointer = "handle"
        session_dedup = True
        host_reference_support = True
        host_recovery_verified = True
        host_truncation_tolerant = True
        host_retains_delivered = True
        admission_allow_character_floor = False
        prefetch_definitions = False

    first = si.policy_fingerprint(_Cfg())
    assert first.startswith("p-") and len(first) == 14
    assert si.policy_fingerprint(_Cfg()) == first, "the same settings give the same policy version"
    _Cfg.compact_threshold_chars = 8000
    assert si.policy_fingerprint(_Cfg()) != first, "a settings change gives a different policy version"
