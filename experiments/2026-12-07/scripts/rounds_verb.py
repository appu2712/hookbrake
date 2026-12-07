import sys, os, json, subprocess, time
sys.path.insert(0,'/tmp/lr')
from drive_verb import arm, ORDER, PACK
ROOT='/tmp/vb'; PROG=ROOT+'/progress-verb.txt'; RES=ROOT+'/verb-results.md'
GRADE_ENV=dict(os.environ); GRADE_ENV['WHEELHOUSE']=PACK+'/wh'
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(a, n, tag):
    logs=f'{ROOT}/{tag}-fl-{a}-{n}'
    w=f'/tmp/gw-{tag}-{a}-{n}'
    r=subprocess.run(['sh',f'{PACK}/grade_generic.sh',f'{PACK}/seed.tgz',f'{logs}/{a}.patch',f'{PACK}/lock.txt',f'{PACK}/baseline_ids.txt',f'{PACK}/config.json',w],capture_output=True,text=True,env=GRADE_ENV,timeout=600)
    verdict=(r.stdout.strip().splitlines() or ['FAIL_grader_crash'])[-1]
    open(f'{logs}/{a}.grade.txt','w').write(r.stdout[-2000:]+r.stderr[-1000:])
    return verdict
def usage(a, n, tag):
    u=None
    for line in open(f'{ROOT}/{tag}-fl-{a}-{n}/{a}.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u or {}
def style_in_rollout(a, n, tag):
    # bind to this run's thread_id from its exec jsonl, then check its rollout file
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
def one(a, n, tag):
    lim=arm(a, n, tag)
    if lim:
        open('/tmp/vb/LIMIT-verb.txt','w').write(f'limit text at verb {tag} {a} {n}\n'); sys.exit(2)
    v=grade(a, n, tag)
    u=usage(a, n, tag)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    rec=f"{tag} {a} run{n}: exit_ok, grade={v}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec, flush=True)
    if tag=='vb':
        open(RES,'a').write(rec+'\n')
    return v
# PRE-LAUNCH CHECK (printed every start; abort if task file changed)
import hashlib
th=hashlib.sha256(open('/tmp/vb/task-flasklogin.md','rb').read()).hexdigest()
print('PRELAUNCH task sha256', th, flush=True)
print('PRELAUNCH task head:', open('/tmp/vb/task-flasklogin.md').read()[:120].replace('\n',' | '), flush=True)
if th!='8fd238e052bd9ffe672b0d948c8f45efff2eea686c29d1d9d0fd0c4b4e4b59b9':
    print('PRELAUNCH ABORT: task file mismatch vs frozen prediction', flush=True); sys.exit(3)
print('PRELAUNCH arms bare/note/digest/both, model gpt-6.2-sol, blocks ORDER', ORDER, flush=True)
# smoke each arm once
for a in ('bare','note','digest','both'):
    m=f'smoke {a} done'
    if done_mark(m): continue
    v=one(a, 901, 'vbsmoke')
    extra=''
    if a in ('note','both'):
        extra='style_marker_in_rollout=%s' % style_in_rollout(a,901,'vbsmoke')
        print(extra, flush=True)
    mark(m+' grade='+v)
# counted: 3 blocks in frozen ORDER
for bi,o in enumerate(ORDER,1):
    for a in o:
        m=f'block{bi} {a} done'
        if done_mark(m): continue
        v=one(a, bi, 'vb')
        mark(m+' grade='+v)
print('VERB counted batch complete', flush=True)
