import json, math, re
ROOT='/tmp/dep7r'
UNC,CA,OUT=2.00,0.10,10.00
def usage(path):
    u=None
    for line in open(path):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u
def grade_of(a,k):
    t=open(f'{ROOT}/dp-dep7-{a}-{k}/{a}.grade.txt').read()
    m=re.findall(r'PASS|FAIL_[a-z_]+',t)
    return m[-1] if m else 'FAIL_grader_crash'
def cost(u): return ((u['input_tokens']-u['cached_input_tokens'])*UNC+u['cached_input_tokens']*CA+u['output_tokens']*OUT)/1e6
def f3fires(a,k):
    n=0
    for line in open(f'{ROOT}/dp-dep7-{a}-{k}/{a}.jsonl'):
        if 'output was redirected' in line: n+=1
    return n
def maxout(a,k):
    mx=0
    for line in open(f'{ROOT}/dp-dep7-{a}-{k}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        p=r.get('payload',r)
        if p.get('type')=='function_call_output':
            o=p.get('output','')
            if isinstance(o,str):
                try:
                    j=json.loads(o); l=len(j.get('output',''))
                except Exception: l=len(o)
                mx=max(mx,l)
    return mx
def hbmarks(a,k):
    n=0
    for line in open(f'{ROOT}/dp-dep7-{a}-{k}/{a}.jsonl'):
        if '[hookbrake:' in line: n+=1
    return n
def ci95(rs):
    m=sum(rs)/len(rs); sd=(sum((x-m)**2 for x in rs)/(len(rs)-1))**0.5 if len(rs)>1 else 0.0
    t={3:4.303,10:2.262}.get(len(rs),4.303)
    c=t*sd/math.sqrt(len(rs)); return m,sd,m-c,m+c
arms=['bare','v3cf','v3cnd','v3cnf']
ns={'bare':10,'v3cf':3,'v3cnd':3,'v3cnf':3}
data={a:{} for a in arms}
for a in arms:
    for k in range(1,ns[a]+1):
        u=usage(f'{ROOT}/dp-dep7-{a}-{k}/{a}.jsonl')
        data[a][k]=dict(u=u,total=u['input_tokens']+u['output_tokens'],grade=grade_of(a,k),cost=cost(u),
                        f3=f3fires(a,k) if a!='bare' else 0, mx=maxout(a,k), hb=hbmarks(a,k) if a!='bare' else 0)
print('== per-run ==')
for a in arms:
    for k in range(1,ns[a]+1):
        d=data[a][k]
        print(f"{a} run{k}: total {d['total']:,} cost ${d['cost']:.4f} grade {d['grade']} maxout {d['mx']:,} f3 {d['f3']} hb_lines {d['hb']}")
print('== matched blocks 1-3 (hook arms vs bare) ==')
for k in range(1,4):
    b=data['bare'][k]['total']
    row=' '.join(f"{a}/bare {data[a][k]['total']/b:.3f}" for a in arms[1:])
    print(f"block {k}: bare {b:,} | {row}")
for a in arms[1:]:
    rs=[data[a][k]['total']/data['bare'][k]['total'] for k in range(1,4)]
    m,sd,lo,hi=ci95(rs)
    agg=sum(data[a][k]['total'] for k in range(1,4))/sum(data['bare'][k]['total'] for k in range(1,4))
    print(f"{a}/bare (n=3 blocks): agg {agg:.3f} mean-pair {m:.3f} CI({lo:.3f},{hi:.3f}) PILOT")
print('== per-arm aggregates (counted runs only) ==')
for a in arms:
    kmax=ns[a]
    t=sum(data[a][k]['total'] for k in range(1,kmax+1)); c=sum(data[a][k]['cost'] for k in range(1,kmax+1))
    i=sum(data[a][k]['u']['input_tokens'] for k in range(1,kmax+1)); ca=sum(data[a][k]['u']['cached_input_tokens'] for k in range(1,kmax+1))
    o=sum(data[a][k]['u']['output_tokens'] for k in range(1,kmax+1))
    p=sum(1 for k in range(1,kmax+1) if data[a][k]['grade']=='PASS')
    st=sum(1 for k in range(1,kmax+1) if data[a][k]['mx']>=50000)
    print(f"{a}: pass {p}/{kmax} STREAMED {st}/{kmax} maxout_max {max(data[a][k]['mx'] for k in range(1,kmax+1)):,} f3 {sum(data[a][k]['f3'] for k in range(1,kmax+1))} in {i:,} cached {ca:,} uncached {i-ca:,} out {o:,} total {t:,} cost ${c:.4f}")
print('== FAIL causes ==')
for a in arms:
    for k in range(1,ns[a]+1):
        if data[a][k]['grade']!='PASS':
            g=open(f'{ROOT}/dp-dep7-{a}-{k}/{a}.grade.txt').read().strip().splitlines()
            print(f"{a} run{k}: {data[a][k]['grade']} :: {g[1] if len(g)>1 else g[0]}")
