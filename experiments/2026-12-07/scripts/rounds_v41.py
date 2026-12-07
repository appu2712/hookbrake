import sys, os, json, subprocess, time, re
sys.path.insert(0,'/tmp/lr')
from drive_v41 import arm, ORDER, PACKS, ARMS
ROOT='/tmp/v41b'; PROG=ROOT+'/progress-v41.txt'; RES=ROOT+'/v41-results.md'
TASKS=('tsr','rbf')
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(a, n, task, tag='dp'):
    logs=f'{ROOT}/{tag}-{task}-{a}-{n}'
    w=f'/tmp/gw-v41-{task}-{a}-{n}'
    ge=dict(os.environ); ge['WHEELHOUSE']=PACKS[task]+'/wheelhouse'
    if task=='tsr':
        cmd=['sh',f'{PACKS[task]}/grade_jest.sh',f'{PACKS[task]}/seed.tgz',f'{logs}/{a}.patch',f'{PACKS[task]}/nm-template.tar.gz',f'{PACKS[task]}/baseline_ids.txt',f'{PACKS[task]}/config.json',w]
    else:
        cmd=['sh',f'{PACKS[task]}/grade_cargo.sh',f'{PACKS[task]}/seed.tgz',f'{logs}/{a}.patch',f'{PACKS[task]}/cargo-registry.tgz',f'{PACKS[task]}/baseline_ids.txt',f'{PACKS[task]}/config.json',w]
    r=subprocess.run(cmd,capture_output=True,text=True,env=ge,timeout=900)
    m=re.findall(r'PASS|FAIL_[a-z_]+', r.stdout)
    verdict=m[-1] if m else 'FAIL_grader_crash'
    open(f'{logs}/{a}.grade.txt','w').write(r.stdout[-2000:]+r.stderr[-1000:])
    return verdict
def usage(a, n, task, tag='dp'):
    u=None
    for line in open(f'{ROOT}/{tag}-{task}-{a}-{n}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u or {}
def one(a, n, task, tag='dp'):
    lim=arm(a, n, task, tag)
    if lim:
        open(ROOT+'/LIMIT-v41.txt','w').write(f'limit text at v4 {tag} {task} {a} {n}\n'); sys.exit(2)
    v=grade(a, n, task, tag)
    u=usage(a, n, task, tag)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    hooks=os.path.exists(f'{ROOT}/{tag}-{task}-{a}-{n}/{a}.hooks.json')
    rec=f"{tag} {task} {a} run{n}: exit_ok, grade={v}, hooks={hooks}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec,flush=True)
    if not os.path.exists(RES): open(RES,'w').write('# V4.1 lazy-startup n=10 tsr+rbf (PREDICTION-V41)\n\n')
    open(RES,'a').write('- '+rec+'\n')
    mark(f'{tag}-{task}-{a}-{n}')
    return v
if __name__=='__main__':
    os.makedirs(ROOT,exist_ok=True)
    if os.path.exists(ROOT+'/LIMIT-v41.txt'):
        print('LIMIT marker present; stopping',flush=True); sys.exit(2)
    for task in TASKS:
        for a in ARMS:
            if done_mark(f'smk-{task}-{a}-0') and os.path.exists(f'{ROOT}/smk-{task}-{a}-0/{a}.patch'):
                continue
            v=one(a,0,task,'smk')
            hp=f'{ROOT}/smk-{task}-{a}-0/{a}.hooks.json'
            ok=os.path.exists(hp) and 'HOOKBRAKE_WRAP_MODE=stream' in open(hp).read()
            if v!='PASS' or not ok:
                open(ROOT+'/SMOKE-FAIL-V41.txt','w').write(f'smoke failed {task} {a} grade={v} hooks_ok={ok}\n'); sys.exit(3)
            mark(f'smk-{task}-{a}-0')
        for bi,o in enumerate(ORDER,1):
            for a in o:
                if done_mark(f'dp-{task}-{a}-{bi}') and os.path.exists(f'{ROOT}/dp-{task}-{a}-{bi}/{a}.patch'):
                    continue
                one(a,bi,task,'dp')
    print('V41-TSR-RBF BATCH DONE',flush=True)
