import sys, os
sys.path.insert(0,'/tmp/lr')
from drive_ent import arm, TASKS
# PRE-LAUNCH CHECK (user 12:50): task words from the driver's actual prompt file vs frozen prediction
print('=== PRE-LAUNCH CHECK (SO1 Codex smoke) ===')
t = TASKS['lh']
words = open(t['task']).read()
print('task file:', t['task'], '| seed:', t['seed'])
print('task first line:', words.splitlines()[0])
import hashlib
print('task sha256:', hashlib.sha256(words.encode()).hexdigest()[:16], '(frozen canonical 2147c25d11e046e1...)')
assert hashlib.sha256(words.encode()).hexdigest().startswith('2147c25d11e046e1'), 'TASK FILE MISMATCH - abort'
print('check PASS: task words = frozen canonical v3; arms bare + v3dr(/tmp/hb/src, v3d-r+prefetch); model gpt-6.2-sol; baseline frozen ent-lh-bare-1..10')
for a,n in (('bare',901),('v3dr',902)):
    if os.path.exists(f'/tmp/lr/so1-lh-{a}-{n}/{a}.patch'): print(f'skip {a}-{n} (done)'); continue
    if arm(a,n,'so1','lh'):
        open('/tmp/lr/LIMIT-so1.txt','w').write(f'limit text at so1 lh {a} {n}\n'); sys.exit(0)
print('SO1 codex smoke pair complete', flush=True)
