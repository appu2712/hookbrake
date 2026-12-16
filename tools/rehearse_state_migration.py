"""Disposable dry rehearsal of docs/STATE_MIGRATION.md; no real state access."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from hookbrake.migration import restore, schema_version
from hookbrake.state import StateStore


def main():
    with TemporaryDirectory(prefix='hb-legacy-rehearsal-') as td:
        work=Path(td); path=work/'state.db'; scratch=work/'scratch.db'
        # Create today's schema, then remove the marker and grants to model an unversioned fixture.
        store=StateStore(path)
        store.record_call('synthetic','Bash','fixture-arg','fixture-rev')
        store.record_metric('synthetic','event',reason='before')
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('DROP TABLE meta'); db.execute('DROP TABLE authorization')
        assert schema_version(path)==0
        StateStore(path).record_metric('synthetic','event',reason='after')
        bak, = work.glob('*.bak')
        restore(bak,scratch)
        with closing(sqlite3.connect(scratch.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            assert db.execute('pragma integrity_check').fetchall()==[('ok',)]
            assert db.execute('select count(*) from tool_calls').fetchone()==(1,)
            assert db.execute('select reason from metrics').fetchall()==[('before',)]
        assert schema_version(scratch)==0 and schema_version(path)==2
        print(json.dumps(dict(legacy_version=0,active_version=2,restored_version=0,integrity='ok',
                              restored_tool_calls=1,restored_metrics=1,post_backup_row_not_restored=True,
                              separate_scratch=True)))


if __name__=='__main__':
    main()
