import sys, os, json, subprocess, time, re
sys.path.insert(0,'/tmp/lr')
from drive_inrt import arm, ORDER, PACK, ARMS
ROOT='/tmp/inrt'; PROG=ROOT+'/progress-inrt.txt'; RES=ROOT+'/inrt-results.md'
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(a, n, tag='dp'):
    logs=f'{ROOT}/{tag}-rbf-{a}-{n}'
    w=f'/tmp/gw-inrt-{a}-{n}'
    ge=dict(os.environ); ge['WHEELHOUSE']=PACK+'/wheelhouse'
    cmd=['sh',f'{PACK}/grade_cargo.sh',f'{PACK}/seed.tgz',f'{logs}/{a}.patch',f'{PACK}/cargo-registry.tgz',f'{PACK}/baseline_ids.txt',f'{PACK}/config.json',w]
    r=subprocess.run(cmd,capture_output=True,text=True,env=ge,timeout=900)
    m=re.findall(r'PASS|FAIL_[a-z_]+', r.stdout)
    verdict=m[-1] if m else 'FAIL_grader_crash'
    open(f'{logs}/{a}.grade.txt','w').write(r.stdout[-2000:]+r.stderr[-1000:])
    return verdict
def usage(a, n, tag='dp'):
    u=None
    for line in open(f'{ROOT}/{tag}-rbf-{a}-{n}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u or {}
def one(a, n, tag='dp'):
    lim=arm(a, n, tag)
    if lim:
        open(ROOT+'/LIMIT-inrt.txt','w').write(f'limit text at inrt {tag} {a} {n}\n'); sys.exit(2)
    v=grade(a, n, tag)
    u=usage(a, n, tag)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    hooks=os.path.exists(f'{ROOT}/{tag}-rbf-{a}-{n}/{a}.hooks.json')
    rec=f"{tag} rbf {a} run{n}: exit_ok, grade={v}, hooks={hooks}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec,flush=True)
    if not os.path.exists(RES): open(RES,'w').write('# INRT inert-hook vs fresh bare n=5x2 (PREDICTION-INERT-V2)\n\n')
    open(RES,'a').write('- '+rec+'\n')
    mark(f'{tag}-{a}-{n}')
    return v
if __name__=='__main__':
    os.makedirs(ROOT,exist_ok=True)
    if os.path.exists(ROOT+'/LIMIT-inrt.txt'):
        print('LIMIT marker present; stopping',flush=True); sys.exit(2)
    for a in ARMS:
        if done_mark(f'smk-{a}-0') and os.path.exists(f'{ROOT}/smk-rbf-{a}-0/{a}.patch'):
            continue
        v=one(a,0,'smk')
        if a=='inrt':
            hp=f'{ROOT}/smk-rbf-{a}-0/{a}.hooks.json'
            ok=os.path.exists(hp) and 'sys.exit(0)' in open(hp).read() and 'hookbrake' not in json.load(open(hp))['hooks']['PreToolUse'][0]['hooks'][0]['command']
        else:
            ok=not os.path.exists(f'{ROOT}/smk-rbf-{a}-0/{a}.hooks.json')
        if v!='PASS' or not ok:
            open(ROOT+'/SMOKE-FAIL-inrt.txt','w').write(f'smoke failed {a} grade={v} hooks_ok={ok}\n'); sys.exit(3)
        mark(f'smk-{a}-0')
    for bi,o in enumerate(ORDER,1):
        for a in o:
            if done_mark(f'dp-{a}-{bi}') and os.path.exists(f'{ROOT}/dp-rbf-{a}-{bi}/{a}.patch'):
                continue
            one(a,bi,'dp')
    print('INRT BATCH DONE',flush=True)
