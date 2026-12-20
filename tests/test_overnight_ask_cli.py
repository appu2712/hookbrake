"""Behavior through real ask CLI and stdio MCP, using synthetic data only."""
from conftest import same_path  # noqa: E402
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hookbrake import bench_multi


@pytest.fixture
def product(tmp_path):
    root = tmp_path / 'repo'
    fixture = dict(bench_multi.task_by_name('wide-dependency-map').files)
    for rel, source in fixture.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'),
               HOOKBRAKE_HOME=str(tmp_path / 'state'), PYTHONDONTWRITEBYTECODE='1')

    def run(*args, stdin=None):
        return subprocess.run([sys.executable, '-m', 'hookbrake.cli', *args], cwd=root,
                              env=env, input=stdin, capture_output=True, text=True, timeout=15)

    yield root, run, fixture


def test_real_ask_definition_and_freshness(product):
    root, run, fixture = product
    result = run('ask', 'where is resolve_target defined')
    assert result.returncode == 0 and 'definition pkg/core.py:4:' in result.stdout
    # POSIX keys: the product and the fixture both speak that form, and str() of a relative path is native on Windows.
    assert {p.relative_to(root).as_posix(): p.read_text(encoding='utf-8') for p in root.rglob('*') if p.is_file()} == fixture
    (root / 'pkg/core.py').write_text('\n' + fixture['pkg/core.py'])
    result = run('ask', 'where is resolve_target defined')
    assert result.returncode == 0 and 'definition pkg/core.py:5:' in result.stdout
    assert 'index refreshed, 1 file(s)' in result.stdout


def test_real_ask_callers_and_impact(product):
    _, run, _ = product
    result = run('ask', 'callers of resolve_target')
    assert result.returncode == 0 and same_path('pkg/modules/mod_000.py:', result.stdout)
    result = run('ask', 'what breaks if resolve_target changes')
    assert result.returncode == 0 and '120 call site(s) in 120 file(s)' in result.stdout
    assert sum(line.startswith('direct: pkg/modules/') for line in result.stdout.splitlines()) == 10
    assert '110 more call sites' in result.stdout
    assert 'indirect: possible dependent via indexed imports: pkg/consumers/registry.py' in result.stdout
    assert 'not proof of breakage' in result.stdout


def test_real_ask_declines_missing_ambiguous_or_unsupported(product):
    _, run, _ = product
    assert run('ask').returncode == 2
    for query, reason in [('callers of absent_symbol', 'no match'),
                          ('callers of resolve_target or get_resolver', 'UNKNOWN: ambiguous'),
                          ('how many lines', 'ask one of')]:
        result = run('ask', query)
        assert result.returncode == 1 and reason in result.stdout


def test_real_ask_declines_bounded_impact(product):
    root, run, _ = product
    (root / 'many.py').write_text('resolve_target(0)\n' * 10_001)
    result = run('ask', 'what breaks if resolve_target changes')
    assert result.returncode == 1 and 'UNKNOWN: lexical scan limit reached' in result.stdout
    assert 'call site(s)' not in result.stdout


def test_forced_stdio_mcp_ask_availability_and_parity(product):
    _, run, _ = product
    query = 'what breaks if resolve_target changes'
    run('ask', query)  # warm so freshness text is comparable
    baseline = run('ask', query)
    requests = [('initialize', {'protocolVersion': '2025-11-25'}), ('tools/list', {}),
                ('tools/call', {'name':'hookbrake_ask', 'arguments':{'query':query}}),
                ('tools/call', {'name':'hookbrake_ask', 'arguments':{'query':'not supported'}})]
    payload = ''.join(json.dumps(dict(jsonrpc='2.0',id=i,method=m,params=p))+'\n'
                      for i,(m,p) in enumerate(requests))
    proc = run('mcp', stdin=payload)
    assert proc.returncode == 0
    init, listing, call, unknown = [json.loads(x)['result'] for x in proc.stdout.splitlines()]
    assert init['protocolVersion'] == '2025-11-25'
    tool = next(t for t in listing['tools'] if t['name'] == 'hookbrake_ask')
    assert tool['inputSchema']['required'] == ['query']
    assert call['structuredContent']['text'] == baseline.stdout.rstrip('\n')
    assert unknown['structuredContent']['found'] is False
