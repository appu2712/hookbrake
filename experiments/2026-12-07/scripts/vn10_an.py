import json, math, re
UNC,CA,OUT=2.00,0.10,10.00
def usage(path):
    u=None
    for line in open(path):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u
def grade_of(a,k):
    t=open(f'/tmp/vb/vn-fl-{a}-{k}/{a}.grade.txt').read()
    m=re.findall(r'PASS|FAIL_[a-z_]+',t)
    return m[-1] if m else 'FAIL_grader_crash'
def style(a,k):
    line=[l for l in open('/tmp/vb/vn10-results.md') if f' {a} run{k}:' in l]
    return 'style=True' in line[0] if line else None
def cost(u): return ((u['input_tokens']-u['cached_input_tokens'])*UNC+u['cached_input_tokens']*CA+u['output_tokens']*OUT)/1e6
def f3fires(a,k):
    n=0
    for line in open(f'/tmp/vb/vn-fl-{a}-{k}/{a}.jsonl'):
        if 'output was redirected' in line: n+=1
    return n
def ci95(rs):
    m=sum(rs)/len(rs); sd=(sum((x-m)**2 for x in rs)/(len(rs)-1))**0.5
    t={10:2.262,9:2.306,8:2.365}[len(rs)] if len(rs) in (8,9,10) else 2.262
    c=t*sd/math.sqrt(len(rs)); return m,sd,m-c,m+c
arms=['bare','v3dr','v3cr']
data={a:{} for a in arms}
for a in arms:
    for k in range(1,11):
        u=usage(f'/tmp/vb/vn-fl-{a}-{k}/{a}.jsonl')
        data[a][k]=dict(u=u,total=u['input_tokens']+u['output_tokens'],grade=grade_of(a,k),cost=cost(u),f3=f3fires(a,k) if a!='bare' else 0,style=style(a,k))
print('block bare_t v3dr_t v3cr_t | dr/bare cr/dr cr/bare | grades(b/dr/cr) f3(dr/cr)')
for k in range(1,11):
    b,d,c=data['bare'][k]['total'],data['v3dr'][k]['total'],data['v3cr'][k]['total']
    print(f"{k:>3} {b:>7} {d:>7} {c:>7} | {d/b:6.3f} {c/d:6.3f} {c/b:6.3f} | {data['bare'][k]['grade'][:4]}/{data['v3dr'][k]['grade'][:12]}/{data['v3cr'][k]['grade'][:12]} {data['v3dr'][k]['f3']}/{data['v3cr'][k]['f3']}")
for pair,(x,y) in {'v3dr/bare':('v3dr','bare'),'v3cr/v3dr':('v3cr','v3dr'),'v3cr/bare':('v3cr','bare')}.items():
    rs=[data[x][k]['total']/data[y][k]['total'] for k in range(1,11)]
    m,sd,lo,hi=ci95(rs)
    agg=sum(data[x][k]['total'] for k in range(1,11))/sum(data[y][k]['total'] for k in range(1,11))
    print(f"{pair}: agg {agg:.3f} mean-pair {m:.3f} sd {sd:.3f} CI({lo:.3f},{hi:.3f})")
for a in arms:
    t=sum(data[a][k]['total'] for k in range(1,11)); c=sum(data[a][k]['cost'] for k in range(1,11))
    i=sum(data[a][k]['u']['input_tokens'] for k in range(1,11)); ca=sum(data[a][k]['u']['cached_input_tokens'] for k in range(1,11))
    o=sum(data[a][k]['u']['output_tokens'] for k in range(1,11))
    p=sum(1 for k in range(1,11) if data[a][k]['grade']=='PASS')
    st=sum(1 for k in range(1,11) if data[a][k]['style'])
    print(f"{a}: pass {p}/10 style {st}/10 f3 {sum(data[a][k]['f3'] for k in range(1,11))} in {i:,} cached {ca:,} uncached {i-ca:,} out {o:,} total {t:,} cost ${c:.4f} median cost ${sorted(data[a][k]['cost'] for k in range(1,11))[4]:.4f}/${sorted(data[a][k]['cost'] for k in range(1,11))[5]:.4f}")
