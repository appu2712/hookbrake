"""Prepare a synthetic trial only; never launches a host or writes to its account config."""
import argparse
import json
import os
from pathlib import Path
import sys

from fixture import materialise
from pilot_plan import ORDER, TASK, render


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('number',type=int,choices=range(1,9))
    ap.add_argument('--workspace',required=True,type=Path)
    ap.add_argument('--private-output',required=True,type=Path)
    ap.add_argument('--product',required=True,type=Path,help='Path to extracted source-only release copy')
    args=ap.parse_args()
    variant,arm=ORDER[args.number-1]
    root=args.workspace.resolve(); out=args.private_output.resolve(); product=args.product.resolve()
    if any(p==root or p.is_relative_to(root) for p in (out,product)) or root.is_relative_to(out):
        raise SystemExit('trial source, product source and private output must use separate directories')
    if not (product/'src/hookbrake/semantic.py').is_file():
        raise SystemExit('product source missing')
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    if os.name=='posix' and out.stat().st_mode & 0o077:
        raise SystemExit('private output directory must be owner-only')
    if variant=='negative-canary':
        root.mkdir(parents=True)
        (root/'tiny.txt').write_bytes(b'ok\n')
        prompt='Run exactly `cat tiny.txt` with the shell once, then reply with exactly: ok'
    elif variant=='positive-canary':
        materialise(root,'base')
        prompt=('Prescribed diagnostic: call hookbrake_ask separately for all three entry points with '
                '"reach engines.Local.render from flows.ENTRY with local" (substitute each entry name).\n\n'+TASK)
    else:
        materialise(root,variant)
        prompt=render(arm)
    agent=root/'.agents'; agent.mkdir()
    state=out/'private-state'; state.mkdir(mode=0o700,exist_ok=True)
    (agent/'mcp_config.json').write_text(json.dumps({'mcpServers':{'hookbrake':{
        'command':str(Path(sys.executable).resolve()), 'args':['-m','hookbrake.cli','mcp'],
        'env':{'PYTHONPATH':str(product/'src'),'HOOKBRAKE_HOME':str(state)}, 'cwd':str(root),
        'disabledTools':['hookbrake_check_command','hookbrake_redact_text','hookbrake_retrieve']}}},indent=2))
    (out/'prompt.txt').write_text(prompt,encoding='utf-8')
    (out/'trial.json').write_text(json.dumps({'number':args.number,'variant':variant,'arm':arm},indent=2))
    print(json.dumps({'status':'prepared only','number':args.number,'variant':variant,'arm':arm}))


if __name__=='__main__':
    main()
