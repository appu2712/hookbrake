"""Reconcile summaries to archived events when there is a unique task/arm/total match."""
import glob
import json
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from hookbrake.pilot import codex_usage


def main():
    raw=Counter()
    unknown=[]
    for p in sorted(Path('runs/p13-multistep/events').glob('*.json')):
        task,arm,_=p.stem.split('--'); events=json.loads(p.read_text()); u=codex_usage(events)
        if u is None:
            unknown.append(p.name)
        else:
            raw[task,arm,u['total_tokens']]+=1
    files = ('p13-multistep/runs.json','p13-multistep/canary.json','p13-hint/runs.json',
             'p13-mcp/runs.json','p13-wide/runs.json')
    for name in files:
        rows=json.loads((Path('runs')/name).read_text())
        matched=0
        unsupported=[]
        for r in rows:
            key=r['task'],r['arm'],r.get('tokens')
            if raw[key]:
                raw[key]-=1; matched+=1
            else:
                unsupported.append({'task':key[0],'arm':key[1],'reported_tokens':key[2]})
        print(json.dumps(dict(file=name,rows=len(rows),matched=matched,unsupported=unsupported,
                              zero=sum(r.get('tokens')==0 for r in rows))))
    print(json.dumps(dict(raw_streams_missing_or_invalid=unknown, unmatched_valid_raw=sum(raw.values()))))
    for name in ('p13-stage1','p13-stage2','p13-w2','p13-w3'):
        for path in sorted((Path('runs')/name).glob('runs*.json')):
            rows=[r for r in json.loads(path.read_text()) if 'task' in r]
            print(json.dumps(dict(file=str(path), rows=len(rows), zero=sum(r.get('tokens')==0 for r in rows),
                                  lacking_both=sum(r.get('tokens') is None and not r.get('usage') for r in rows))))


if __name__=='__main__':
    main()
