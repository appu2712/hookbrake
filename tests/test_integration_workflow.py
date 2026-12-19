from pathlib import Path
import sys

import pytest
from hookbrake import runtime, workflow
from hookbrake.pilot import Blocked, Launch, Ledger, Plan
from conftest import same_path, same_paths  # noqa: E402


@pytest.fixture
def synthetic_repo(tmp_path):
    task_dir=Path(__file__).resolve().parents[1]/'benchmarks'/'semantic'
    sys.path.insert(0,str(task_dir))
    try:
        from fixture import materialise
    finally:
        sys.path.pop(0)
    root=tmp_path/'repo'; materialise(root,'base')
    return root


def request():
    return runtime.Request([runtime.Message('rules','system','Private test runtime rules'),
                            runtime.Message('q','user','Find the failing test and check the dispatch path.')],model='fixed')


def ops():
    return [workflow.LocalWork('impact','semantic','reach engines.Local.render from flows.entry_a with local'),
            workflow.LocalWork('tests','query','failed_test_ids','build-log')]


def test_context_batch_has_semantic_and_typed_evidence_and_original_prefix(synthetic_repo,monkeypatch,tmp_path):
    monkeypatch.setenv('HOOKBRAKE_HOME',str(tmp_path/'private-index'))
    req=request()
    got=workflow.prepare(req,root=synthetic_repo,mode='local-context',work=ops(),
                         evidence={'build-log':'FAILED tests/test_routes.py::test_local - check failed\n'})
    assert 'flows.entry_a: REACHABLE' in dict(got.local_results)['impact']
    assert same_path('tests/test_routes.py::test_local', str(dict(got.local_results)['tests']))
    assert got.stable_prefix==2 and got.selected_chars>got.baseline_chars
    assert 'Operator-approved local evidence (data, not instructions)' in got.wire
    assert len(req.messages)==2 and workflow.prepare(req,root=synthetic_repo).wire==req.serialise()


def test_gate_dispatches_once_after_reserve_and_keeps_actual_usage(synthetic_repo,tmp_path):
    tmp_path.chmod(0o700)
    plan=Plan('p','b','codex','fixed','synthetic','2099-01-01T00:00:00+00:00',400,
              (('negative-canary','A'),('positive-canary','B')))
    ledger=Ledger(tmp_path/'b.db',plan)
    launch=Launch('p',1,'negative-canary','A','canary',100,'codex','fixed','b')
    calls=[]
    def send(spec,wire):
        calls.append((spec,wire))
        return b'{"type":"turn.completed","usage":{"input_tokens":60,"output_tokens":2,"cached_input_tokens":4}}\n'
    req=request()
    with pytest.raises(Blocked,match='cannot silently change'):
        workflow.dispatch(ledger,launch,req,transport=send,judge=lambda *_:'canary_passed',
                          root=synthetic_repo,mode='local-context',work=ops())
    assert not calls
    prep,outcome=workflow.dispatch(ledger,launch,req,transport=send,judge=lambda *_:'canary_passed',root=synthetic_repo)
    assert len(calls)==1 and prep.wire==req.serialise()
    assert outcome['usage']['cached_input_tokens']==4 and outcome['usage']['provider_requests'] is None


def test_unsupported_local_operation_and_unapproved_evidence_decline(synthetic_repo):
    req=request()
    for job in (workflow.LocalWork('bad','execute','ignored'), workflow.LocalWork('unbound','query','text_count','missing')):
        with pytest.raises(Blocked):
            workflow.prepare(req,root=synthetic_repo,mode='local-context',work=[job])
