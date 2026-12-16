"""No transport, no host calls: reject/resume/cap tests with synthetic event streams."""
from dataclasses import replace
import json
from pathlib import Path
import sqlite3

import pytest
from hookbrake.pilot import Blocked, Ledger, Plan, codex_usage


def stream(i=60,o=10,c=20):
    return (json.dumps({'type':'turn.completed','usage':{'input_tokens':i,'output_tokens':o,
                       'cached_input_tokens':c}})+'\n').encode()


@pytest.fixture
def stage(tmp_path):
    tmp_path.chmod(0o700)
    plan=Plan('abc','build','codex','fixed-model','synthetic-grant','2099-01-01T00:00:00Z'.replace('Z','+00:00'),
              230,(('negative-canary','A'),('positive-canary','B'),('base','A'),('base','B')))
    return tmp_path/'ledger.db',plan


def reserve(ledger,task,arm,upper=75):
    return ledger.reserve(task,arm,upper,host='codex',model='fixed-model',build_sha='build')


def test_absent_or_invalid_usage_never_returns_zero():
    assert codex_usage([]) is None
    assert codex_usage([{'type':'turn.completed','usage':{}}]) is None
    assert codex_usage([json.loads(stream(i=2,c=10))]) is None
    assert codex_usage([json.loads(stream())]*2) is None
    got=codex_usage([json.loads(stream())]); assert got['total_tokens']==70 and got['provider_requests'] is None


def test_restart_preserves_pending_reservation_and_missing_usage(stage):
    p,plan=stage; a=Ledger(p,plan)
    n=reserve(a,'negative-canary','A'); b=Ledger(p,plan)
    with pytest.raises(Blocked,match='unreconciled'):
        reserve(b,'negative-canary','A')
    result=b.reconcile(n,b'{"type":"turn.completed"}\n',status='canary_passed')
    assert result['usage'] is None and result['status']=='integrity_failure'
    with sqlite3.connect(p) as db:
        assert db.execute('SELECT reserve,usage FROM attempt').fetchone()==(75,None)
    with pytest.raises(Blocked):
        reserve(Ledger(p,plan),'positive-canary','B')


def test_canaries_and_failures_count_and_budget_survives_restarts(stage):
    p,plan=stage; a=Ledger(p,plan)
    with pytest.raises(Blocked):
        reserve(a,'base','A')
    for task,arm in plan.order[:2]:
        n=reserve(a,task,arm); a.reconcile(n,stream(),status='canary_passed')
    a=Ledger(p,plan)
    n=reserve(a,'base','A'); a.reconcile(n,stream(),status='void')
    with pytest.raises(Blocked,match='remaining cap'):
        reserve(a,'base','B')
    assert reserve(a,'base','B',20)==4
    a.reconcile(4,stream(i=12,o=3,c=4),status='wrong')
    with pytest.raises(Blocked,match='exhausted'):
        reserve(a,'base','B',1)


def test_mismatch_overrun_and_drift_stop_the_lane(stage):
    p,plan=stage; a=Ledger(p,plan)
    with pytest.raises(Blocked,match='drift'):
        Ledger(p,replace(plan,model='not-same'))
    n=reserve(a,'negative-canary','A')
    assert a.reconcile(n,stream(),status='canary_passed',claimed_tokens=0)['status']=='integrity_failure'
    with pytest.raises(Blocked): reserve(a,'positive-canary','B')


def test_reservation_overrun_is_recorded_and_blocks(stage):
    p,plan=stage; a=Ledger(p,plan)
    n=reserve(a,'negative-canary','A',65)
    r=a.reconcile(n,stream(),status='canary_passed')
    assert r['status']=='overrun' and r['usage']['total_tokens']==70
    with pytest.raises(Blocked): reserve(a,'positive-canary','B')


def test_missing_tool_identity_is_partial_not_a_duplicate_count():
    from hookbrake.canary_guards import call_accounting
    tool={'type':'command_execution','command':'echo x'}
    row=call_accounting([{'type':'item.started','item':tool},{'type':'item.completed','item':tool},
                         {'type':'turn.completed'}])
    assert row['provider_requests'] is None
    assert row['telemetry_status']=='partial'
    assert row['tool_calls']==0  # no identifiable items; this is not the run's total
    assert 'not provider request bounds' in row['round_trip_scope']
