import json, glob, re, os, sys
from datetime import datetime as dt2
# usage: timeline_an.py <path-substring> <label> [mtime-cut-iso]
# prints per-rollout: n API-ish boundaries, n polls (write_stdin with empty chars), and
# for each poll the preceding command + its wall time; plus per-command wall times.
pat, label = sys.argv[1], sys.argv[2]
cut = dt2.fromisoformat(sys.argv[3]).timestamp() if len(sys.argv)>3 else 0
def rows(f):
    evs=[]
    for line in open(f,errors='replace'):
        try: r=json.loads(line)
        except: continue
        ts=r.get('timestamp'); p=r.get('payload',{})
        if not ts or not isinstance(p,dict): continue
        pt=p.get('type')
        if pt=='custom_tool_call':
            inp=p.get('input','')
            m=re.search(r'"?cmd"?\s*:\s*"((?:[^"\\]|\\.){0,100})',inp)
            cmd=(m.group(1) if m else inp[:80]).replace('\\n',' ')[:90]
            if 'write_stdin' in inp:
                mc=re.search(r'chars":"((?:[^"\\]|\\.)*)"',inp)
                chars=mc.group(1) if mc else ''
                evs.append([ts,'EPOLL' if chars=='' else 'CALL', 'stdin:'+chars[:60] if chars else 'stdin:EMPTY'])
            else:
                evs.append([ts,'CALL',cmd])
        elif pt=='custom_tool_call_output':
            evs.append([ts,'OUT',len(str(p.get('output','')))])
    return evs
tot_polls=0; tot=0; agg=[]
for f in sorted(glob.glob('/home/sandbox/.codex/sessions/2026/12/*/*.jsonl')):
    if os.path.getmtime(f)<cut: continue
    head=open(f,errors='replace').read(40000)
    if pat not in head: continue
    evs=rows(f); tot+=1
    calls=[]; polls=[]
    for i,(ts,kind,info) in enumerate(evs):
        if kind=='CALL': calls.append((ts,info,None))
        elif kind=='OUT' and calls and calls[-1][2] is None:
            t0=dt2.fromisoformat(calls[-1][0].replace('Z','+00:00')); t1=dt2.fromisoformat(ts.replace('Z','+00:00'))
            calls[-1]=(calls[-1][0],calls[-1][1],round((t1-t0).total_seconds(),1))
        elif kind=='EPOLL':
            prev=calls[-1] if calls else None
            polls.append((ts,info[:60],prev))
    tot_polls+=len(polls)
    agg.append((os.path.basename(f)[8:27],len(calls),len(polls),[(c[1][:40],c[2]) for c in calls],[(p[2][1][:40],p[2][2]) for p in polls if p[2]]))
print(f'== {label}: rollouts={tot} total_polls={tot_polls} avg_polls={tot_polls/max(tot,1):.1f}')
for name,nc,np_,cmds,pl in agg:
    print(f'{name} calls={nc} polls={np_}')
    for c,w in cmds: print(f'   cmd {w}s  {c}')
    for c,w in pl: print(f'   POLL after {w}s  {c}')
