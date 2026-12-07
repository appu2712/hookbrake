import os,sys,subprocess,shutil,json,time
ROOT='/tmp/lr'; CX=os.path.expanduser('~/cx/node_modules/.bin/codex')
SEED='/tmp/lr/ll2/seed.tgz'; TASK='/tmp/lr/ll2-task.md'
def sh(c,cwd=None,env=None,**k): return subprocess.run(c,shell=True,cwd=cwd,env=env,capture_output=True,text=True,**k)
def workdir(n):
    d=f'{ROOT}/ll2run-bare-{n}'; shutil.rmtree(d,ignore_errors=True); os.makedirs(d)
    sh(f'tar xzf {SEED} --strip-components=1 -C {d}')
    sh('git init -q && git config core.autocrlf false && printf "\n.agents/\n.codex/\n.pytest_cache/\n__pycache__/\n*.pyc\n" >> .git/info/exclude && git add -A && git -c user.name=hb -c user.email=hb@example.com commit -q -m baseline',cwd=d)
    return d
def run(n):
    d=workdir(n); logs=f'{ROOT}/ll2p-bare-{n}'; os.makedirs(logs,exist_ok=True)
    env=dict(os.environ); env['PATH']='/tmp/ent/venv-click/bin:'+env['PATH']
    env['COLUMNS']='200'
    for v in ('HOOKBRAKE_CODEX_MODE','HOOKBRAKE_SOURCE_PASSTHROUGH','HOOKBRAKE_CMD_LOG','PYTHONPATH'): env.pop(v,None)
    prompt=open(TASK).read()
    open(f'{logs}/bare.prompt.txt','w').write(prompt); open(f'{logs}/bare.flags.txt','w').write('bare probe, no hook')
    t0=time.time()
    with open(f'{logs}/bare.jsonl','w') as o, open(f'{logs}/bare.err.txt','w') as e:
        try: p=subprocess.run([CX,'exec','--json','--trust','--dangerously-bypass-approvals-and-sandbox','--dangerously-bypass-hook-trust','-C',d,'-'],input=prompt,text=True,stdout=o,stderr=e,env=env,timeout=1800); rc=p.returncode
        except subprocess.TimeoutExpired: rc=-999
    secs=int(time.time()-t0)
    open(f'{logs}/bare.attempts.txt','a').write(f'end exit={rc} seconds={secs}\n')
    sh(f'git add -A && git -c core.autocrlf=false diff --cached --binary --output={logs}/bare.patch',cwd=d)
    mx=0
    for line in open(f'{logs}/bare.jsonl'):
        try: j=json.loads(line)
        except: continue
        it=j.get('item') or {}
        agg=it.get('aggregated_output')
        if isinstance(agg,str): mx=max(mx,len(agg))
    cls='STREAMED' if mx>50000 else 'REDIRECTED'
    open(f'{logs}/bare.class.txt','w').write(f'{cls} max_agg_output={mx} seconds={secs} exit={rc}\n')
    print(f'run ll2-bare-{n} exit {rc} {secs}s class={cls} maxagg={mx}',flush=True)
    txt=open(f'{logs}/bare.jsonl').read()+open(f'{logs}/bare.err.txt').read()
    return any(s in txt.lower() for s in ('usage limit','usage_limit','rate limit','credits','out of credit','purchase'))
if __name__=='__main__':
    run(int(sys.argv[1]))
