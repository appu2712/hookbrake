"""Versioned state format: version recorded, backup taken, rollback tested, newer files refused."""
from __future__ import annotations

import sqlite3

import pytest

from hookbrake import migration
from hookbrake.state import StateStore


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "state.db"
    StateStore(path)
    return path


def test_a_fresh_store_is_at_the_current_version(db):
    migration.migrate(db)
    assert migration.schema_version(db) == migration.STATE_SCHEMA_VERSION


def test_a_pre_versioning_file_reports_version_zero_and_migrates_forward(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE tool_calls (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()
    assert migration.schema_version(path) == 0
    record = migration.migrate(path)
    assert record["before"] == 0
    assert record["after"] == migration.STATE_SCHEMA_VERSION
    assert record["backup"], "a file that existed before the migration must be backed up"


def test_the_backup_is_a_real_copy_that_restores(tmp_path):
    path = tmp_path / "state.db"
    store = StateStore(path)
    store.record_metric("s1", "event", reason="before")
    bak = migration.backup(path)
    store.record_metric("s1", "event", reason="after")
    migration.restore(bak, path)
    conn = sqlite3.connect(str(path))
    reasons = [r[0] for r in conn.execute("SELECT reason FROM metrics").fetchall()]
    conn.close()
    assert reasons == ["before"], "restore must bring the file back to the moment of the backup"


def test_a_newer_file_is_refused_and_left_untouched(tmp_path):
    path = tmp_path / "future.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta VALUES ('schema_version', '99')")
    conn.commit()
    conn.close()
    before = path.read_bytes()
    with pytest.raises(migration.NewerStateError):
        migration.migrate(path)
    assert path.read_bytes() == before


def test_a_failing_migration_rolls_back_to_the_backup(tmp_path, monkeypatch):
    # A pre-versioning file, built by hand: StateStore would migrate it on open and leave nothing to roll back.
    path = tmp_path / "state.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE metrics (id INTEGER PRIMARY KEY, ts REAL, session_id TEXT, event_type TEXT, "
                 "chars_saved INTEGER DEFAULT 0, secrets_redacted INTEGER DEFAULT 0, reason TEXT DEFAULT '')")
    conn.execute("INSERT INTO metrics (ts, session_id, event_type, chars_saved, secrets_redacted, reason) "
                 "VALUES (1, 's', 'e', 0, 0, 'keep-me')")
    conn.commit()
    conn.close()

    def _boom(_conn):
        raise RuntimeError("bad migration")

    monkeypatch.setattr(migration, "MIGRATIONS", [(1, migration._migrate_1), (2, _boom)])
    with pytest.raises(migration.MigrationError) as exc:
        migration.migrate(path)
    assert "rolled back" in str(exc.value)
    assert migration.schema_version(path) == 0
    assert list(tmp_path.glob("*.bak"))
    conn = sqlite3.connect(str(path))
    reasons = [r[0] for r in conn.execute("SELECT reason FROM metrics").fetchall()]
    conn.close()
    assert reasons == ["keep-me"], "the failed migration must not lose the original rows"


def test_state_store_snapshots_committed_wal_before_schema_change(tmp_path):
    from contextlib import closing
    path = tmp_path / 'state.db'
    with closing(sqlite3.connect(path)) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA wal_autocheckpoint=0')
        db.execute('CREATE TABLE metrics (id INTEGER PRIMARY KEY, ts REAL, session_id TEXT, event_type TEXT, '
                   'chars_saved INTEGER DEFAULT 0, secrets_redacted INTEGER DEFAULT 0, reason TEXT DEFAULT "")')
        db.execute("INSERT INTO metrics VALUES (1,1,'s','m',0,0,'legacy-wal-row')")
        db.commit()
        assert path.with_name('state.db-wal').stat().st_size > 0
        StateStore(path)
        bak, = tmp_path.glob('*.bak')
        scratch=tmp_path/'restore.db'
        migration.restore(bak,scratch)
    with closing(sqlite3.connect(scratch)) as db:
        assert db.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
        assert db.execute('SELECT reason FROM metrics').fetchall()==[('legacy-wal-row',)]
        assert 'gross_chars' not in [row[1] for row in db.execute('PRAGMA table_info(metrics)')]
    assert migration.schema_version(scratch)==0


def test_state_store_does_not_modify_future_database(tmp_path):
    from contextlib import closing
    path=tmp_path/'future.db'
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        db.execute("INSERT INTO meta VALUES ('schema_version','999')")
        db.commit()
    before=path.read_bytes()
    with pytest.raises(migration.NewerStateError):
        StateStore(path)
    assert path.read_bytes()==before
