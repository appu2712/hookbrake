import json, math, re, sys
NEW=sys.argv[1]; NEWTAG=sys.argv[2]; OLDBARE=sys.argv[3]; OLDTAG=sys.argv[4]
ARMS=sys.argv[5].split(',')  # hook arms to compare
UNC,CA,OUT=2.00,0.10,10.00
def usage(path):
    u=None
    for line in open(path):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u
def grade_of(root,tag,a,k):
    t=open(f'{root}/{tag}-{a}-{k}/{a}.grade.txt').read()
    m=re.findall(r'PASS|FAIL_[a-z_]+',t)
    return m[-1] if m else 'FAIL_grader_crash'
def cost(u): return ((u['input_tokens']-u['cached_input_tokens'])*UNC+u['cached_input_tokens']*CA+u['output_tokens']*OUT)/1e6
def ci95(rs):
    m=sum(rs)/len(rs); sd=(sum((x-m)**2 for x in rs)/(len(rs)-1))**0.5 if len(rs)>1 else 0.0
    t={3:4.303,10:2.262}.get(len(rs),2.262)
    c=t*sd/math.sqrt(len(rs)); return m,sd,m-c,m+c
bare={}
bt=[]; bp=0
for k in range(1,11):
    u=usage(f'{OLDBARE}/dp-{OLDTAG}-bare-{k}/bare.jsonl')
    g=grade_of(OLDBARE,f'dp-{OLDTAG}','bare',k)
    bare[k]=dict(u=u,total=u['input_tokens']+u['output_tokens'],grade=g,cost=cost(u))
    bt.append(u['input_tokens']+u['output_tokens']); bp+= g=='PASS'
print(f'== frozen bare baseline ({OLDBARE}): pass {bp}/10 mean_total {sum(bt)/10:,.0f} cost ${sum(b["cost"] for b in bare.values()):.4f}')
for a in ARMS:
    rs=[]; tt=[]; ps=0; csum=0; ins=0; ca=0; unc=0; outs=0
    for k in range(1,11):
        u=usage(f'{NEW}/dp-{NEWTAG}-{a}-{k}/{a}.jsonl')
        g=grade_of(NEW,f'dp-{NEWTAG}',a,k)
        t=u['input_tokens']+u['output_tokens']; tt.append(t); ps+= g=='PASS'; csum+=cost(u)
        ins+=u['input_tokens']; ca+=u['cached_input_tokens']; unc+=u['input_tokens']-u['cached_input_tokens']; outs+=u['output_tokens']
        rs.append(t/bare[k]['total'])
        print(f'{a} block {k}: total {t:,} vs bare {bare[k]["total"]:,} ratio {t/bare[k]["total"]:.3f} grade {g}')
    m,sd,lo,hi=ci95(rs)
    claim = 'CLAIM' if hi<1.00 and ps>=bp else 'NO CLAIM'
    print(f'== {a}: pass {ps}/10 agg {sum(tt)/sum(bt):.3f} mean-pair {m:.3f} CI({lo:.3f},{hi:.3f}) -> {claim} (rule: CI upper<1.00 AND pass>=bare)')
    print(f'   tokens: in {ins:,} cached {ca:,} uncached {unc:,} out {outs:,} total {sum(tt):,} cost ${csum:.4f}')
