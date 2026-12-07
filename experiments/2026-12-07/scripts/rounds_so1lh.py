import sys,os
sys.path.insert(0,'/tmp/lr')
from drive_agll1 import arm
PROG='/tmp/lr/progress-so1lh.txt'
for k in range(1,11):
    done=open(PROG).read() if os.path.exists(PROG) else ''
    if f'lh {k} bare done' in done: continue
    if os.path.exists(f'/tmp/lr/so1lh-lh-bare-{k}/bare.patch') and os.path.getsize(f'/tmp/lr/so1lh-lh-bare-{k}/bare.patch')>0:
        open(PROG,'a').write(f'lh {k} bare done\n'); continue
    stop=arm('bare',k,'so1lh','lh')
    open(PROG,'a').write(f'lh {k} bare done\n')
    if stop:
        open(PROG,'a').write('STOP-LIMIT-TEXT\n'); print('STOP: limit/credit text detected'); sys.exit(2)
print('ALL DONE')
