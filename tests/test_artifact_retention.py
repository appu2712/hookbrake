"""HB-10: stored artifacts and their index have no retention bound, and nothing prunes them.

Every compaction that digests a long log writes the raw output under `artifacts/` and a row in
`artifact-index.sqlite3`. Nothing ever removes either: the directory grows for the life of the
install, and the index grows with it, including rows for files a user deleted by hand. These tests
pin the explicit route - `artifacts.prune` and `hookbrake artifact --prune` - and the two properties that make
it safe to run: it is a dry run unless told otherwise, and it keeps the index honest.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from hookbrake import artifacts


def _store(artifacts_dir: Path, handle: str, text: str, *, created: float, session: str = "s1") -> Path:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    path = artifacts_dir / f"{handle}.log"
    path.write_text(text, encoding="utf-8")
    artifacts.index_artifact(artifacts_dir, handle, path, text, session_id=session)
    with sqlite3.connect(artifacts.index_path(artifacts_dir)) as conn:
        conn.execute("UPDATE artifact SET created = ? WHERE handle = ?", (created, handle))
        conn.commit()
    return path


def _handles(artifacts_dir: Path) -> list[str]:
    with sqlite3.connect(artifacts.index_path(artifacts_dir)) as conn:
        return [row[0] for row in conn.execute("SELECT handle FROM artifact ORDER BY handle").fetchall()]


@pytest.fixture()
def store(tmp_path: Path) -> Path:
    d = tmp_path / "artifacts"
    now = time.time()
    _store(d, "aaaa00000001", "old output\n" * 50, created=now - 40 * 86400)
    _store(d, "bbbb00000002", "middle output\n" * 50, created=now - 5 * 86400)
    _store(d, "cccc00000003", "fresh output\n" * 50, created=now - 60)
    return d


def test_prune_is_a_dry_run_unless_apply_is_passed(store: Path) -> None:
    """The default must not delete: a user reading the report has not agreed to anything yet."""
    res = artifacts.prune(store, keep_days=1)

    assert res["dry_run"] is True
    assert {r["handle"] for r in res["removed"]} == {"aaaa00000001", "bbbb00000002"}
    assert res["freed_bytes"] > 0
    # Nothing actually went away.
    assert (store / "aaaa00000001.log").exists()
    assert (store / "bbbb00000002.log").exists()
    assert _handles(store) == ["aaaa00000001", "bbbb00000002", "cccc00000003"]


def test_prune_removes_artifacts_past_the_age_bound_and_their_index_rows(store: Path) -> None:
    """The age bound deletes the file and the index row; the newest artifact survives."""
    res = artifacts.prune(store, keep_days=30, dry_run=False)

    assert res["dry_run"] is False
    assert [r["handle"] for r in res["removed"]] == ["aaaa00000001"]
    assert not (store / "aaaa00000001.log").exists()
    assert (store / "cccc00000003.log").exists()
    assert _handles(store) == ["bbbb00000002", "cccc00000003"]
    assert res["freed_bytes"] == len(("old output\n" * 50).encode())


def test_prune_deletes_the_oldest_until_the_store_is_under_a_size_bound(store: Path) -> None:
    """A size bound walks oldest-first and stops as soon as the store fits."""
    total = sum(p.stat().st_size for p in store.glob("*.log"))
    oldest = (store / "aaaa00000001.log").stat().st_size

    res = artifacts.prune(store, keep_days=0, keep_bytes=total - oldest, dry_run=False)

    # Removing just the oldest is enough to fit, so the two newer ones stay.
    assert [r["handle"] for r in res["removed"]] == ["aaaa00000001"]
    assert _handles(store) == ["bbbb00000002", "cccc00000003"]
    assert sum(p.stat().st_size for p in store.glob("*.log")) <= total - oldest


def test_prune_drops_index_rows_whose_file_is_already_gone(store: Path) -> None:
    """A hand-deleted artifact leaves a row pointing at nothing; prune clears it instead of leaking it."""
    (store / "bbbb00000002.log").unlink()

    res = artifacts.prune(store, keep_days=3650, dry_run=False)

    assert res["orphaned_index_rows"] == ["bbbb00000002"]
    assert "bbbb00000002" not in _handles(store)
    assert set(_handles(store)) == {"aaaa00000001", "cccc00000003"}


def test_the_prune_flag_reports_a_dry_run_and_deletes_only_with_apply(store: Path, tmp_path: Path) -> None:
    """The CLI route exists, reports in text, and needs --apply to delete."""
    from hookbrake import cli

    home = tmp_path / "home"
    (home / "artifacts").mkdir(parents=True)
    for p in store.glob("*.log"):
        (home / "artifacts" / p.name).write_bytes(p.read_bytes())
    # Point the index at the copied files: index rows carry absolute paths.
    with sqlite3.connect(artifacts.index_path(store)) as src, sqlite3.connect(artifacts.index_path(home / "artifacts")) as dst:
        dst.executescript(
            "CREATE TABLE IF NOT EXISTS artifact (handle TEXT PRIMARY KEY, path TEXT, sha256 TEXT, bytes INTEGER,"
            " session TEXT, workspace TEXT, command TEXT, created REAL, parser TEXT, parser_version TEXT);"
            "CREATE TABLE IF NOT EXISTS event (handle TEXT, idx INTEGER, identity TEXT, status TEXT, kind TEXT,"
            " code TEXT, path TEXT, line INTEGER, col INTEGER, expected TEXT, actual TEXT, byte_start INTEGER,"
            " byte_end INTEGER);"
        )
        for row in src.execute("SELECT handle, path, sha256, bytes, session, workspace, command, created, parser,"
                               " parser_version FROM artifact"):
            row = list(row)
            row[1] = str(home / "artifacts" / Path(row[1]).name)
            dst.execute("INSERT OR REPLACE INTO artifact VALUES (?,?,?,?,?,?,?,?,?,?)", row)
        dst.commit()

    old = os.environ.get("HOOKBRAKE_HOME")
    os.environ["HOOKBRAKE_HOME"] = str(home)
    try:
        assert cli.main(["artifact", "--prune", "--keep-days", "30", "--json"]) == 0
        assert (home / "artifacts" / "aaaa00000001.log").exists()
        assert cli.main(["artifact", "--prune", "--keep-days", "30", "--apply", "--json"]) == 0
        assert not (home / "artifacts" / "aaaa00000001.log").exists()
        assert (home / "artifacts" / "cccc00000003.log").exists()
    finally:
        if old is None:
            os.environ.pop("HOOKBRAKE_HOME", None)
        else:
            os.environ["HOOKBRAKE_HOME"] = old
