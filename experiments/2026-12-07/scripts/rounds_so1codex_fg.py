import sys, os
sys.path.insert(0,'/tmp/lr')
from drive_ent import arm
PROG='/tmp/lr/progress-so1codex.txt'
n=0
for k in range(1,11):
    done=open(PROG).read() if os.path.exists(PROG) else ''
    if f'lh {k} v3dr done' in done: continue
    if os.path.exists(f'/tmp/lr/so1-lh-v3dr-{k}/v3dr.patch') and os.path.getsize(f'/tmp/lr/so1-lh-v3dr-{k}/v3dr.patch')>0:
        open(PROG,'a').write(f'lh {k} v3dr done\n'); continue
    if arm('v3dr',k,'so1','lh'):
        open('/tmp/lr/LIMIT-so1.txt','w').write(f'limit text at so1 codex v3dr {k}\n'); sys.exit(2)
    open(PROG,'a').write(f'lh {k} v3dr done\n')
    n+=1
    if n>=1:
        print(f'FG: completed one run (lh {k}), exiting for next invocation', flush=True); sys.exit(0)
print('SO1 codex counted batch complete: v3dr 1..10', flush=True)
