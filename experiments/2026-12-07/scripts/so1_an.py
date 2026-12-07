import json, math, os
def run_stats(path):
    usage=None; cmds=0
    for line in open(path):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': usage=r['usage']
        if r.get('type')=='item.completed' and r.get('item',{}).get('type')=='command_execution': cmds+=1
    return usage, cmds
def marker_count(path, needle):
    n=0
    for line in open(path):
        if needle in line: n+=1
    return n
B='/tmp/ent/ent-lh-bare-%d/bare.jsonl'; V='/tmp/lr/so1-lh-v3dr-%d/v3dr.jsonl'
UNC,CA,OUT=2.00,0.10,10.00  # per 1M, gpt-6.2-sol
rows=[]
for k in range(1,11):
    bu,bc=run_stats(B%k); vu,vc=run_stats(V%k)
    bt=bu['input_tokens']+bu['output_tokens']; vt=vu['input_tokens']+vu['output_tokens']
    rows.append(dict(k=k,
        bare_in=bu['input_tokens'],bare_cached=bu['cached_input_tokens'],bare_out=bu['output_tokens'],bare_total=bt,bare_cmds=bc,
        v_in=vu['input_tokens'],v_cached=vu['cached_input_tokens'],v_out=vu['output_tokens'],v_total=vt,v_cmds=vc,
        ratio=vt/bt,delta=vt-bt,
        prefetch=marker_count(V%k,'[hookbrake: matched definitions inline]'),
        f3=marker_count(V%k,'output was redirected')))
def cost(inp,cached,out): return ((inp-cached)*UNC + cached*CA + out*OUT)/1e6
sb=sum(r['bare_total'] for r in rows); sv=sum(r['v_total'] for r in rows)
ratios=[r['ratio'] for r in rows]
mean=sum(ratios)/10
sd=(sum((x-mean)**2 for x in ratios)/9)**0.5
ci=2.262*sd/math.sqrt(10)
cb=sum(cost(r['bare_in'],r['bare_cached'],r['bare_out']) for r in rows)
cv=sum(cost(r['v_in'],r['v_cached'],r['v_out']) for r in rows)
print('pair  bare_total  v3dr_total  ratio   delta   cmds(b/v)  prefetch f3')
for r in rows:
    print(f"{r['k']:>3} {r['bare_total']:>10} {r['v_total']:>10} {r['ratio']:>7.3f} {r['delta']:>+8} {r['bare_cmds']:>5}/{r['v_cmds']:<3} {r['prefetch']:>6} {r['f3']:>3}")
print(f"\naggregate ratio {sv/sb:.3f}  (bare {sb:,} vs v3dr {sv:,})")
print(f"mean-pair {mean:.3f}  sd {sd:.3f}  95% CI ({mean-ci:.3f},{mean+ci:.3f})")
print(f"mean cmds/run: bare {sum(r['bare_cmds'] for r in rows)/10:.1f}  v3dr {sum(r['v_cmds'] for r in rows)/10:.1f}")
print(f"prefetch fired runs: {sum(1 for r in rows if r['prefetch']>0)}/10, total marks {sum(r['prefetch'] for r in rows)}")
print(f"F3 redirect marks: {sum(r['f3'] for r in rows)}")
print(f"cost: bare ${cb:.3f}  v3dr ${cv:.3f}  (uncached $2.00 / cached $0.10 / output $10.00 per 1M, gpt-6.2-sol)")
print(f"bare arm sums: in {sum(r['bare_in'] for r in rows):,} cached {sum(r['bare_cached'] for r in rows):,} out {sum(r['bare_out'] for r in rows):,}")
print(f"v3dr arm sums: in {sum(r['v_in'] for r in rows):,} cached {sum(r['v_cached'] for r in rows):,} out {sum(r['v_out'] for r in rows):,}")
