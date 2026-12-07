import sys, os, json, subprocess, time, re
sys.path.insert(0,'/tmp/lr')
from drive_tsryh10 import arm, ORDER, PACK, ARMS
ROOT='/tmp/tsryh10'; PROG=ROOT+'/progress-tsryh10.txt'; RES=ROOT+'/tsryh10-results.md'
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(a, n, tag='dp'):
    logs=f'{ROOT}/{tag}-tsr-{a}-{n}'
    w=f'/tmp/gw-tsryh10-{a}-{n}'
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
        open(ROOT+'/LIMIT-tsryh10.txt','w').write(f'limit text at tsryh10 {tag} {a} {n}\n'); sys.exit(2)
    v=grade(a, n, tag)
    u=usage(a, n, tag)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    hooks=os.path.exists(f'{ROOT}/{tag}-tsr-{a}-{n}/{a}.hooks.json') if a != 'bare' else 'n/a'
    rec=f"{tag} {a} run{n}: exit_ok, grade={v}, hooks={hooks}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec,flush=True)
    if not os.path.exists(RES): open(RES,'w').write('# TSR-YH10 tsr yield-hint claim test n=10x2 (PREDICTION-TSRYH-10)\n\n')
    open(RES,'a').write('- '+rec+'\n')
    mark(f'{tag}-{a}-{n}')
    return v
def smoke():
    ok=True
    for a in ARMS:
        if done_mark(f'smk-{a}-0') and os.path.exists(f'{ROOT}/smk-tsr-{a}-0/{a}.patch'):
            print(f'skip smoke {a} (done)',flush=True); continue
        v=one(a, 0, 'smk')
        if a != 'bare':
            hp=f'{ROOT}/smk-tsr-{a}-0/{a}.hooks.json'
            if not (os.path.exists(hp) and 'additionalContext' in open(hp).read()):
                print(f'SMOKE FAIL {a}: hooks missing or no additionalContext',flush=True); ok=False
        else:
            if os.path.exists(f'{ROOT}/smk-tsr-{a}-0/{a}.hooks.json'):
                print('SMOKE FAIL bare: unexpected hooks.json',flush=True); ok=False
    return ok
if __name__=='__main__':
    if os.path.exists(ROOT+'/LIMIT-tsryh10.txt'):
        print('LIMIT marker present; refusing to run',flush=True); sys.exit(2)
    if not smoke():
        open(ROOT+'/SMOKE-FAIL-tsryh10.txt','w').write('smoke failed; see log\n'); sys.exit(3)
    mark('smoke-passed')
    for bi, o in enumerate(ORDER, start=1):
        for a in o:
            if done_mark(f'dp-{a}-{bi}') and os.path.exists(f'{ROOT}/dp-tsr-{a}-{bi}/{a}.patch'):
                print(f'skip {a}-{bi} (done)',flush=True); continue
            one(a, bi)
    print('TSRYH10 BATCH DONE',flush=True)
