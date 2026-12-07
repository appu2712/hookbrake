import sys, os, json, subprocess, time
sys.path.insert(0,'/tmp/lr')
from drive_dep7 import arm, ORDER, PACK, ARMS
ROOT='/tmp/dep7r'; PROG=ROOT+'/progress-dep7.txt'; RES=ROOT+'/dep7-results.md'
GRADE_ENV=dict(os.environ); GRADE_ENV['WHEELHOUSE']=PACK+'/wheelhouse'
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(a, n, tag='dp'):
    logs=f'{ROOT}/{tag}-dep7-{a}-{n}'
    w=f'/tmp/gw-{tag}-{a}-{n}'
    r=subprocess.run(['sh',f'{PACK}/grade_generic.sh',f'{PACK}/seed.tgz',f'{logs}/{a}.patch',f'{PACK}/lock.txt',f'{PACK}/baseline_ids.txt',f'{PACK}/config.json',w],capture_output=True,text=True,env=GRADE_ENV,timeout=600)
    import re
    m=re.findall(r'PASS|FAIL_[a-z_]+', r.stdout)
    verdict=m[-1] if m else 'FAIL_grader_crash'
    open(f'{logs}/{a}.grade.txt','w').write(r.stdout[-2000:]+r.stderr[-1000:])
    return verdict
def usage(a, n, tag='dp'):
    u=None
    for line in open(f'{ROOT}/{tag}-dep7-{a}-{n}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u or {}
def one(a, n, tag='dp'):
    lim=arm(a, n, tag)
    if lim:
        open(ROOT+'/LIMIT-dep7.txt','w').write(f'limit text at dep7 {tag} {a} {n}\n'); sys.exit(2)
    v=grade(a, n, tag)
    u=usage(a, n, tag)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    hooks=os.path.exists(f'{ROOT}/{tag}-dep7-{a}-{n}/{a}.hooks.json') if a in ARMS[1:] else 'n/a'
    rec=f"{tag} {a} run{n}: exit_ok, grade={v}, hooks={hooks}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec,flush=True)
    if not os.path.exists(RES): open(RES,'w').write('# DEP7 ablation pilot probe (PREDICTION-DEP7-ABLATION; bare n=10, hook arms n=3; no claims from n=3)\n\n')
    open(RES,'a').write('- '+rec+'\n')
    mark(f'{tag}-{a}-{n}')
    return v
def smoke():
    ok=True
    for a in ARMS:
        if done_mark(f'smk-{a}-0') and os.path.exists(f'{ROOT}/smk-dep7-{a}-0/{a}.patch'):
            print(f'skip smoke {a} (done)',flush=True); continue
        v=one(a, 0, 'smk')
        if a in ARMS[1:]:
            hp=f'{ROOT}/smk-dep7-{a}-0/{a}.hooks.json'
            if not os.path.exists(hp):
                print(f'SMOKE FAIL {a}: no hooks.json',flush=True); ok=False
    return ok
if __name__=='__main__':
    if os.path.exists(ROOT+'/LIMIT-dep7.txt'):
        print('LIMIT marker present; refusing to run',flush=True); sys.exit(2)
    if not smoke():
        open(ROOT+'/SMOKE-FAIL-dep7.txt','w').write('smoke failed; see log\n'); sys.exit(3)
    mark('smoke-passed')
    for bi, o in enumerate(ORDER, start=1):
        for a in o:
            if done_mark(f'dp-{a}-{bi}') and os.path.exists(f'{ROOT}/dp-dep7-{a}-{bi}/{a}.patch'):
                print(f'skip {a}-{bi} (done)',flush=True); continue
            one(a, bi)
    print('DEP7 ABLATION BATCH DONE',flush=True)
