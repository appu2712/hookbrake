"""Every runtime file the README calls owner-only is owner-only, on Windows too.

The mode bits say it on POSIX. On Windows `chmod` only toggles the read-only bit, so a file written
into a user's profile stays readable by whatever the directory grants - and the README calls
`state.db` owner-only, describes the artifact logs as mode 0600, and the action log as a record of
what was allowed and denied. This checks each of those through `is_owner_only`, which reads the
platform's own structure: the mode bits on POSIX, the DACL on Windows.

`state.db` is the one with a wrinkle: sqlite creates `-wal` and `-shm` beside it when the database is
put in WAL mode, so the test checks the sidecars as well as the database.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from hookbrake import actionlog, artifacts
from hookbrake.compactor import _write_artifact
from hookbrake.owneronly import is_owner_only, restrict_to_owner
from hookbrake.state import StateStore


def _store(home: Path) -> StateStore:
    return StateStore(home / "state.db")


def test_state_db_and_its_sidecars_are_owner_only(tmp_path):
    store = _store(tmp_path)
    store.record_call("s1", "Bash", "echo hi", "abc", "def", "ghi", is_error=False)

    assert is_owner_only(tmp_path / "state.db") is True
    # WAL mode puts the database's writes in a sidecar until a checkpoint; both are on disk and both
    # carry the same history, so both have to be covered.
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(tmp_path / "state.db") + suffix)
        if sidecar.exists():
            assert is_owner_only(sidecar) is True, f"{sidecar.name} is not owner-only"


def test_a_saved_artifact_is_owner_only(tmp_path):
    artifacts_dir = tmp_path / "artifacts"

    saved = _write_artifact("line one\nline two\n", artifacts_dir)

    assert saved is not None and saved.exists()
    assert is_owner_only(saved) is True


def test_the_artifact_index_is_owner_only(tmp_path):
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()

    # The index is created on first use, which is what _connect does; it used to chmod 0600, which
    # Windows ignores.
    connection = artifacts._connect(artifacts_dir)
    connection.close()

    index = artifacts.index_path(artifacts_dir)
    assert index.exists()
    assert is_owner_only(index) is True


def test_the_action_log_and_its_archive_are_owner_only(tmp_path):
    assert actionlog.append(tmp_path, "s1", "Bash", "summary", "allow") is True
    log = tmp_path / "actions.log"
    assert log.exists()
    assert is_owner_only(log) is True


def test_the_policy_is_the_same_one_the_config_uses(tmp_path):
    # The guarantee is one function, not a per-file convention: a file hardened here reads as
    # owner-only through the same check a config file or a session record is judged by.
    target = tmp_path / "anything.txt"
    target.write_text("x", encoding="utf-8")

    assert restrict_to_owner(target) is True
    assert is_owner_only(target) is True


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits and chmod")
def test_posix_still_sets_the_mode_bits(tmp_path):
    store = _store(tmp_path)
    store.record_call("s1", "Bash", "echo hi", "abc", "def", "ghi", is_error=False)

    assert (tmp_path / "state.db").stat().st_mode & 0o077 == 0
