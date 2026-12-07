import sys, os, json, subprocess, time
sys.path.insert(0,'/tmp/lr')
from drive_ll2 import run
ROOT='/tmp/lr'; PROG='/tmp/ll2/progress-ll2p.txt'; RES='/tmp/ll2/ll2p-results.md'
os.makedirs('/tmp/ll2',exist_ok=True)
def done_mark(m):
    return os.path.exists(PROG) and m in open(PROG).read()
def mark(m):
    open(PROG,'a').write(m+'\n')
def grade(n):
    logs=f'{ROOT}/ll2p-bare-{n}'
    w=f'/tmp/gw-ll2p-{n}'
    r=subprocess.run(['sh','/tmp/ent/grader/grade_ent.sh','massfail-ll2',f'{logs}/bare.patch',w],capture_output=True,text=True,timeout=600)
    verdict=(r.stdout.strip().splitlines() or ['FAIL_grader_crash'])[-1]
    open(f'{logs}/bare.grade.txt','w').write(r.stdout[-2000:]+r.stderr[-1000:])
    return verdict
def usage(n):
    u=None
    for line in open(f'{ROOT}/ll2p-bare-{n}/bare.jsonl'):
        try: r=json.loads(line)
        except: continue
        if r.get('type')=='turn.completed': u=r['usage']
    return u or {}
def one(n):
    lim=run(n)
    if lim:
        open('/tmp/ll2/LIMIT-ll2p.txt','w').write(f'limit text at ll2p bare {n}\n'); sys.exit(2)
    v=grade(n)
    u=usage(n)
    unc=(u.get('input_tokens',0)-u.get('cached_input_tokens',0))
    cost=(unc*2.00+u.get('cached_input_tokens',0)*0.10+u.get('output_tokens',0)*10.00)/1e6
    cls=open(f'{ROOT}/ll2p-bare-{n}/bare.class.txt').read().strip()
    rec=f"ll2p bare run{n}: exit_ok, grade={v}, class={cls}, in={u.get('input_tokens')} cached={u.get('cached_input_tokens')} uncached={unc} out={u.get('output_tokens')} reasoning={u.get('reasoning_output_tokens')} cost=${cost:.4f}"
    print(rec,flush=True)
    mode='a' if os.path.exists(RES) else 'w'
    if mode=='w': open(RES,'w').write('# LL2 Codex bare probe (addendum2) ll2-r fixture\n\n')
    open(RES,'a').write('- '+rec+'\n')
    mark(f'bare-{n}')
    return v
if __name__=='__main__':
    ns=[int(x) for x in sys.argv[1:]] or list(range(1,6))
    for n in ns:
        if done_mark(f'bare-{n}') and os.path.exists(f'{ROOT}/ll2p-bare-{n}/bare.patch'):
            print(f'skip bare-{n} (done)',flush=True); continue
        one(n)
    print('LL2PROBE BATCH DONE',flush=True)
