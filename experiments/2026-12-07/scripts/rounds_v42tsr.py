import sys, os, json, subprocess, time, re
sys.path.insert(0,'/tmp/lr')
from drive_v42tsr import arm, ORDER, PACK, ARMS
ROOT='/tmp/v42tsr'; PROG=ROOT+'/progress-v42tsr.txt'; RES=ROOT+'/v42tsr-results.md'
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(a, n, tag='dp'):
    logs=f'{ROOT}/{tag}-tsr-{a}-{n}'
    w=f'/tmp/gw-v42tsr-{a}-{n}'
    ge=dict(os.environ); ge['WHEELHOUSE']=PACK+'/wheelhouse'
    cmd=['sh',f'{PACK}/grade_jest.sh',f'{PACK}/seed.tgz',f'{logs}/{a}.patch',f'{PACK}/nm-template.tar.gz',f'{PACK}/baseline_ids.txt',f'{PACK}/config.json',w]
    r=subprocess.run(cmd,capture_output=True,text=True,env=ge,timeout=900)
    m=re.findall(r'PASS|FAIL_[a-z_]+', r.stdout)
    verdict=m[-1] if m else 'FAIL_grader_crash'
    open(f'{logs}/{a}.grade.txt','w').write(r.stdout[-2000:]+r.stderr[-1000:])
    return verdict
def usage(a, n, tag='dp'):
    u=None
    for line in open(f'{ROOT}/{tag}-tsr-{a}-{n}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u or {}
def one(a, n, tag='dp'):
    lim=arm(a, n, tag)
    if lim:
        open(ROOT+'/LIMIT-v42tsr.txt','w').write(f'limit text at v42 {tag} {a} {n}\n'); sys.exit(2)
    v=grade(a, n, tag)
    u=usage(a, n, tag)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    hooks=os.path.exists(f'{ROOT}/{tag}-tsr-{a}-{n}/{a}.hooks.json')
    rec=f"{tag} tsr {a} run{n}: exit_ok, grade={v}, hooks={hooks}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec,flush=True)
    if not os.path.exists(RES): open(RES,'w').write('# V42-TSR yield-hint + v41s vs fresh bare n=5x3 (PREDICTION-V42-TSR)\n\n')
    open(RES,'a').write('- '+rec+'\n')
    mark(f'{tag}-{a}-{n}')
    return v
def smoke_ok(a):
    p=f'{ROOT}/smk-tsr-{a}-0/{a}.hooks.json'
    if a=='bare': return not os.path.exists(p)
    if not os.path.exists(p): return False
    txt=open(p).read()
    if a=='v41s': return 'HOOKBRAKE_WRAP_MODE=stream' in txt
    if a=='yhint': return 'additionalContext' in txt and 'yield_time_ms 30000' in txt
    return False
if __name__=='__main__':
    os.makedirs(ROOT,exist_ok=True)
    if os.path.exists(ROOT+'/LIMIT-v42tsr.txt'):
        print('LIMIT marker present; stopping',flush=True); sys.exit(2)
    for a in ARMS:
        if done_mark(f'smk-{a}-0') and os.path.exists(f'{ROOT}/smk-tsr-{a}-0/{a}.patch'):
            continue
        v=one(a,0,'smk')
        ok=smoke_ok(a)
        if v!='PASS' or not ok:
            open(ROOT+'/SMOKE-FAIL-v42tsr.txt','w').write(f'smoke failed {a} grade={v} hooks_ok={ok}\n'); sys.exit(3)
        mark(f'smk-{a}-0')
    for bi,o in enumerate(ORDER,1):
        for a in o:
            if done_mark(f'dp-{a}-{bi}') and os.path.exists(f'{ROOT}/dp-tsr-{a}-{bi}/{a}.patch'):
                continue
            one(a,bi,'dp')
    print('V42TSR BATCH DONE',flush=True)
