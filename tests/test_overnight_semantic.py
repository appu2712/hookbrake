"""Match the frozen oracle via the actual product; never run repository code in the answerer."""
import csv
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest
from hookbrake.semantic import Trace

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'benchmarks' / 'semantic'
spec = importlib.util.spec_from_file_location('semantic_fixture', DATA / 'fixture.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
with (DATA / 'truth.tsv').open() as stream:
    ROWS = list(csv.DictReader(stream, delimiter='\t'))


@pytest.mark.parametrize('row', ROWS, ids=[r['variant']+'-'+r['mode'] for r in ROWS])
def test_semantic_ask_matches_independent_table(tmp_path, row):
    root = tmp_path / 'fixture'
    fixture.materialise(root, row['variant'])
    for entry in ('entry_a','entry_b','entry_external'):
        query = f"reach {row['changed']} from flows.{entry} with {row['mode']}"
        got = subprocess.run([sys.executable, '-m','hookbrake.cli','ask',query], cwd=root,
                             env=dict(os.environ, PYTHONPATH=str(ROOT/'src')), text=True,
                             capture_output=True, timeout=10)
        verdict = row[entry]
        assert got.returncode == int(verdict == 'UNKNOWN'), got.stderr
        assert f'flows.{entry}: {verdict}' in got.stdout
        assert 'Assumptions: mode=' in got.stdout
        if verdict != 'UNKNOWN':
            assert 'public.py:1 explicit import/re-export' in got.stdout
            assert 'alias propagated' in got.stdout
            assert 'Decoy' not in got.stdout


def test_edit_invalidates_and_cycle_and_limit_decline(tmp_path):
    root = tmp_path / 'fixture'
    fixture.materialise(root,'base')
    def verdict():
        return Trace(root).verdict('engines.Local.render','flows.entry_a','local')[0]
    assert verdict() == 'REACHABLE'
    (root / 'dispatch.py').write_text(fixture.sources('contrast')['dispatch.py'])
    assert verdict() == 'NOT_REACHABLE_IN_SCOPE'
    (root / 'dispatch.py').write_text('from public import choose\n')
    assert verdict() == 'UNKNOWN'
    (root / 'dispatch.py').write_text('#'*40_000)
    assert verdict() == 'UNKNOWN'


def test_duplicate_binding_and_unsupported_call_are_not_negative(tmp_path):
    root = tmp_path / 'fixture'
    fixture.materialise(root,'base')
    p=root/'flows.py'
    src=p.read_text(encoding='utf-8')
    p.write_text(src + '\ndef entry_a(mode):\n    return "another"\n')
    result=Trace(root).verdict('engines.Local.render','flows.entry_a','local')
    assert result[0]=='UNKNOWN' and 'duplicate' in result[1][0]
    p.write_text(src.replace('engine.render()', 'engine.render(value=mode)'))
    assert Trace(root).verdict('engines.Local.render','flows.entry_a','local')[0]=='UNKNOWN'


def test_grader_validates_complete_goldens_and_rejects_contradiction():
    import json
    spec = importlib.util.spec_from_file_location('pilot_plan', DATA/'pilot_plan.py')
    plan = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(DATA))
    try:
        spec.loader.exec_module(plan)
    finally:
        sys.path.pop(0)
    def row(verdict, impl):
        return dict(verdict=verdict,implementation=impl,evidence=['dispatch.py:4','flows.py:4'])
    local=row('REACHABLE','engines.Local.render')
    remote=row('NOT_REACHABLE_IN_SCOPE','engines.Remote.render')
    external=dict(verdict='UNKNOWN',implementation=None,evidence=['flows.py:15'])
    base=json.dumps(dict(entry_a=local,entry_b=remote,entry_external=external))
    contrast=json.dumps(dict(entry_a=remote,entry_b=local,entry_external=external))
    assert plan.grade(base,'base')['correct']
    assert plan.grade(contrast,'contrast')['correct']
    assert not plan.grade(base,'contrast')['correct']
    assert not plan.grade(base + ' contradictory extra text','base')['gradeable']
    assert plan.render('B') == plan.CUE+'\n\n'+plan.render('A')
    assert plan.count_only('base')==plan.count_only('contrast')


def test_semantic_mcp_is_forced_and_matches_cli(tmp_path):
    import json
    root=tmp_path/'controlled'; fixture.materialise(root,'base')
    env=dict(os.environ,PYTHONPATH=str(ROOT/'src'),HOOKBRAKE_HOME=str(tmp_path/'state'))
    query='reach engines.Local.render from flows.entry_a with local'
    base=subprocess.run([sys.executable,'-m','hookbrake.cli','ask',query],cwd=root,env=env,
                        text=True,capture_output=True,check=True,timeout=10)
    cmds=[('initialize',{'protocolVersion':'2025-11-25'}),('tools/list',{}),
          ('tools/call',{'name':'hookbrake_ask','arguments':{'query':query}}),
          ('tools/call',{'name':'hookbrake_ask','arguments':{'query':query,'root':str(tmp_path)}})]
    payload=''.join(json.dumps(dict(jsonrpc='2.0',id=i,method=m,params=p))+'\n' for i,(m,p) in enumerate(cmds))
    got=subprocess.run([sys.executable,'-m','hookbrake.cli','mcp'],cwd=root,env=env,input=payload,
                       text=True,capture_output=True,check=True,timeout=10)
    _, tools, call, refused=[json.loads(x)['result'] for x in got.stdout.splitlines()]
    assert any(t['name']=='hookbrake_ask' and 'reach module.Class.method' in t['description'] for t in tools['tools'])
    assert call['structuredContent']['text']==base.stdout.rstrip('\n')
    assert refused['structuredContent']['error']=='semantic_root_outside_workspace'


def test_stream_grading_requires_visible_expected_canary_payloads():
    import json
    sys.path.insert(0,str(DATA))
    try:
        from grade_stream import read_stream
    finally:
        sys.path.pop(0)
    u=dict(input_tokens=220,output_tokens=5,thinking_tokens=3,cache_read_tokens=0,total_tokens=225)
    def e(kind,**payload):
        return dict(event=kind,**{kind:payload})
    def raw(events):
        return '\n'.join(json.dumps(x) for x in events).encode()
    init=e('init',model='model',tools=['mcp__hookbrake__hookbrake_ask','run_command'])
    terminal=e('result',status='SUCCESS',response='ok',usage=u)
    neg=e('step_update',step_type='tool',step_index=3,tool_name='run_command',tool_info={'output':'ok\n'})
    assert read_stream(raw([init,neg,terminal]),'antigravity','negative-canary')['correct']
    assert not read_stream(raw([neg,terminal]),'antigravity','negative-canary')['gradeable']
    assert read_stream(raw([init,neg]),'antigravity','base')['usage'] is None


def test_the_trace_reads_sources_where_the_platform_has_no_o_nofollow(tmp_path, monkeypatch):
    """Windows has no os.O_NOFOLLOW, and the tracer used to refuse every read there.

    That refusal turned every reach query on Windows into UNKNOWN - a platform-shaped hole rather than a safety
    property, and invisible on Linux because the attribute exists. Hiding the attribute here runs the fallback path on
    a POSIX machine: the trace must still answer, and a symlinked module must still be refused.
    """
    import hookbrake.semantic as semantic

    root = tmp_path / 'fixture'
    fixture.materialise(root, 'base')
    assert Trace(root).verdict('engines.Local.render', 'flows.entry_a', 'local')[0] == 'REACHABLE'

    # Both POSIX-only flags go: hiding only O_NOFOLLOW left the next one to fail on the runner, which is exactly the
    # mistake this test is here to prevent.
    for flag in ('O_NOFOLLOW', 'O_NONBLOCK'):
        monkeypatch.delattr(semantic.os, flag, raising=False)
    assert not hasattr(semantic.os, 'O_NOFOLLOW') and not hasattr(semantic.os, 'O_NONBLOCK')
    assert Trace(root).verdict('engines.Local.render', 'flows.entry_a', 'local')[0] == 'REACHABLE'
    # The answer's "looked at N indexed files" is len(trace.hashes), so the refusal showed up there as zero too.
    # Pinning it stops a future refusal from reading as "the repository has no files".
    answer = semantic.answer('reach engines.Local.render from flows.entry_a with local', root)
    assert answer.looked_at > 0, 'the trace read no modules with O_NOFOLLOW absent'

    # The safety property survives the fallback: a module that is a symlink is refused, not followed.
    target = root / 'engines.py'
    real = root / 'engines_real.py'
    target.rename(real)
    try:
        target.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("this platform will not create a symlink for the test: the second half cannot be built here")
    verdict, evidence = Trace(root).verdict('engines.Local.render', 'flows.entry_a', 'local')
    assert verdict == 'UNKNOWN' and 'symlink' in evidence[0]
