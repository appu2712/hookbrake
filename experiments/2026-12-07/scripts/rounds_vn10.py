import sys, os, json, subprocess, time
sys.path.insert(0,'/tmp/lr')
from drive_vn10 import arm, ORDER, PACK, ARMS
ROOT='/tmp/vb'; PROG=ROOT+'/progress-vn10.txt'; RES=ROOT+'/vn10-results.md'
GRADE_ENV=dict(os.environ); GRADE_ENV['WHEELHOUSE']=PACK+'/wh'
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(a, n, tag='vn'):
    logs=f'{ROOT}/{tag}-fl-{a}-{n}'
    w=f'/tmp/gw-{tag}-{a}-{n}'
    r=subprocess.run(['sh',f'{PACK}/grade_generic.sh',f'{PACK}/seed.tgz',f'{logs}/{a}.patch',f'{PACK}/lock.txt',f'{PACK}/baseline_ids.txt',f'{PACK}/config.json',w],capture_output=True,text=True,env=GRADE_ENV,timeout=600)
    import re
    m=re.findall(r'PASS|FAIL_[a-z_]+', r.stdout)
    verdict=m[-1] if m else 'FAIL_grader_crash'
    open(f'{logs}/{a}.grade.txt','w').write(r.stdout[-2000:]+r.stderr[-1000:])
    return verdict
def usage(a, n, tag='vn'):
    u=None
    for line in open(f'{ROOT}/{tag}-fl-{a}-{n}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u or {}
def style_in_rollout(a, n, tag='vn'):
    import glob
    tid=None
    for line in open(f'{ROOT}/{tag}-fl-{a}-{n}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='thread.started': tid=r.get('thread_id'); break
    if not tid: return 'no-thread-id'
    hits=[f for f in glob.glob(os.path.expanduser('~/.codex/sessions/2026/12/*/rollout-*.jsonl')) if tid in f]
    for f in hits:
        for ln in open(f,errors='ignore'):
            if '[hookbrake:style]' not in ln: continue
            try:
                r=json.loads(ln); p=r.get('payload',{})
                if p.get('role')=='developer': return True
            except Exception: pass
    return False
def one(a, n, tag='vn'):
    lim=arm(a, n, tag)
    if lim:
        open('/tmp/vb/LIMIT-vn10.txt','w').write(f'limit text at vn10 {tag} {a} {n}\n'); sys.exit(2)
    v=grade(a, n, tag)
    u=usage(a, n, tag)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    style=style_in_rollout(a, n, tag) if a in ('v3dr','v3cr') else 'n/a'
    rec=f"{tag} {a} run{n}: exit_ok, grade={v}, style={style}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec,flush=True)
    if not os.path.exists(RES): open(RES,'w').write('# VN10 note+digest counted n=10 blocks (PREDICTION-VN10)\n\n')
    open(RES,'a').write('- '+rec+'\n')
    mark(f'{a}-{n}')
    return v
if __name__=='__main__':
    # block order: one run per arm per block, per-block shuffled (ORDER[0..9])
    for bi, o in enumerate(ORDER, start=1):
        for a in o:
            if done_mark(f'{a}-{bi}') and os.path.exists(f'{ROOT}/vn-fl-{a}-{bi}/{a}.patch'):
                print(f'skip {a}-{bi} (done)',flush=True); continue
            one(a, bi)
    print('VN10 BATCH DONE',flush=True)
