"""Operator reserve/reconcile CLI. Does not launch provider requests."""
import argparse
import json
from pathlib import Path
from hookbrake.pilot import Launch, Ledger, Plan
from grade_stream import read_stream
from pilot_plan import ORDER


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--plan',type=Path,required=True,help='Private, operator-reviewed immutable grant JSON')
    p.add_argument('--ledger',type=Path,required=True,help='One stable private SQLite path for this host')
    p.add_argument('--number',type=int,required=True,choices=range(1,9))
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--reserve',type=int,help='Reserve this many tokens before launch')
    mode.add_argument('--reconcile',type=Path,help='Read the preserved raw event stream')
    p.add_argument('--actual-host',choices=('codex','antigravity'))
    p.add_argument('--actual-model')
    p.add_argument('--actual-build')
    p.add_argument('--actual-protocol-sha')
    p.add_argument('--actual-kind',choices=('canary','comparison','diagnostic'))
    p.add_argument('--actual-experiment',choices=('adoption','end-to-end'))
    args=p.parse_args()
    plan=Plan(**{**json.loads(args.plan.read_text()),'order':tuple(ORDER)})
    if plan.token_cap>600_000:
        p.error('plan exceeds this protocol maximum')
    ledger=Ledger(args.ledger,plan)
    task,arm=ORDER[args.number-1]
    if args.reserve is not None:
        n=ledger.reserve(Launch(args.actual_protocol_sha,args.number,task,arm,args.actual_kind,args.reserve,
                                args.actual_host,args.actual_model,args.actual_build,args.actual_experiment))
        assert n==args.number
        print(json.dumps({'reserved':n,'attempt_token_reservation':args.reserve,'arm':arm,'task':task}))
    else:
        raw=args.reconcile.read_bytes()
        grade=read_stream(raw,plan.host,task)
        if not grade['gradeable'] or (plan.host=='antigravity' and grade.get('init_model')!=plan.model):
            status='integrity_failure'
        elif task.endswith('-canary'):
            status='canary_passed' if grade['correct'] else 'canary_failed'
        else:
            status='correct' if grade['correct'] else 'wrong'
        result=ledger.reconcile(args.number,raw,status=status)
        print(json.dumps({'attempt':args.number,'status':result['status'],'usage':result['usage'],
                          'stream_sha256':result['stream_sha']}))
        if result['status'] in ('integrity_failure','canary_failed','overrun'):
            raise SystemExit(2)


if __name__=='__main__':
    main()
