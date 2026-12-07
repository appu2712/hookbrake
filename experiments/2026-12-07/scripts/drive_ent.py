import os,sys,subprocess,shutil,json,time
ROOT='/tmp/lr'; PY=ROOT+'/venv/bin/python'; CX=os.path.expanduser('~/cx/node_modules/.bin/codex')
HB={'v2':'/tmp/pub-v2arm/src','v3b':'/tmp/pub-v2/src','v3dr':'/tmp/hb/src'}
def sh(c,cwd=None,env=None,**k): return subprocess.run(c,shell=True,cwd=cwd,env=env,capture_output=True,text=True,**k)
TASKS={
 'mf': {'seed':'/tmp/ent/massfail-seed.tgz','task':'/tmp/ent/task.md','pypath':'src','env':{'COLUMNS':'200'}},
 'lh': {'seed':'/tmp/ent/longhaul-seed.tgz','task':'/tmp/ent/longhaul-task.md','pypath':'src','env':{'COLUMNS':'200'}},
}
def workdir(name,task):
    T=TASKS[task]
    d=f'{ROOT}/{name}'; shutil.rmtree(d,ignore_errors=True); os.makedirs(d)
    sh(f'tar xzf '+T['seed']+f' --strip-components=1 -C {d}')
    sh('git init -q && git config core.autocrlf false && printf "\\n.agents/\\n.codex/\\n.pytest_cache/\\n__pycache__/\\n*.pyc\\n" >> .git/info/exclude && git add -A && git -c user.name=hb -c user.email=hb@example.com commit -q -m baseline',cwd=d)
    return d
def arm(a,n,tag='ent',task='mf'):
    T=TASKS[task]
    d=workdir(f'{tag}run-{task}-{a}-{n}',task); logs=f'{ROOT}/{tag}-{task}-{a}-{n}'; os.makedirs(logs,exist_ok=True)
    env=dict(os.environ); env['PATH']='/tmp/ent/venv-click/bin:'+env['PATH']
    env['PYTHONPATH']=T['pypath']+(':'+HB[a] if a in HB else '')
    env.update(T['env'])
    for v in ('HOOKBRAKE_CODEX_MODE','HOOKBRAKE_SOURCE_PASSTHROUGH','HOOKBRAKE_CMD_LOG'): env.pop(v,None)
    gl=f'{ROOT}/guard-fires.log'; cl=f'{ROOT}/cmd-log.jsonl'
    for f in (gl,cl):
        if os.path.exists(f): os.remove(f)
    if a in HB:
        mode='full'; hbsrc=HB[a]
        e2=dict(env); e2['HOOKBRAKE_CODEX_MODE']=mode; e2['PYTHONPATH']=hbsrc
        r=sh(f'{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hb\',\'install\',\'--codex\'];sys.exit(main())"',cwd=d,env=e2)
        if r.returncode!=0: print('INSTALL FAILED',r.stderr[-400:],flush=True); return True
        pre=f'HOOKBRAKE_CODEX_MODE={mode} HOOKBRAKE_GUARD_LOG={gl} HOOKBRAKE_CMD_LOG={cl} PYTHONPATH={hbsrc} '
        hp=d+'/.codex/hooks.json'; j=json.load(open(hp))
        for g in j['hooks']['PreToolUse']:
            for h in g['hooks']:
                if 'hookbrake' in h['command'] and 'hook --harness codex' in h['command']:
                    h['command']=f'env {pre}{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hookbrake\',\'hook\',\'--harness\',\'codex\'];sys.exit(main())"'
        json.dump(j,open(hp,'w'),indent=2)
        env['HOOKBRAKE_CODEX_MODE']=mode
        env['HOOKBRAKE_CMD_LOG']=cl
    prompt=open(T['task']).read()
    LEAN=[]
    open(f'{logs}/{a}.prompt.txt','w').write(prompt); open(f'{logs}/{a}.flags.txt','w').write(' '.join(LEAN))
    t0=time.time()
    with open(f'{logs}/{a}.jsonl','w') as o, open(f'{logs}/{a}.err.txt','w') as e:
        try: p=subprocess.run([CX,'exec','--json','--trust']+LEAN+['--dangerously-bypass-approvals-and-sandbox','--dangerously-bypass-hook-trust','-C',d,'-'],input=prompt,text=True,stdout=o,stderr=e,env=env,timeout=1800); rc=p.returncode
        except subprocess.TimeoutExpired: rc=-999
    open(f'{logs}/{a}.attempts.txt','a').write(f'end exit={rc} seconds={int(time.time()-t0)}\n')
    for f,dst in ((cl,f'{a}.cmds.jsonl'),(gl,f'{a}.guard-fires.txt')):
        if os.path.exists(f): shutil.copy(f,f'{logs}/{dst}')
    sh(f'git add -A && git -c core.autocrlf=false diff --cached --binary --output={logs}/{a}.patch',cwd=d)
    txt=open(f'{logs}/{a}.jsonl').read()+open(f'{logs}/{a}.err.txt').read()
    print(f'run {task}-{a}-{n} exit {rc} {int(time.time()-t0)}s',flush=True)
    return any(s in txt.lower() for s in ('usage limit','usage_limit','rate limit','credits','out of credit','purchase'))
if __name__=='__main__':
    a,n=sys.argv[1],int(sys.argv[2]); t=sys.argv[3] if len(sys.argv)>3 else 'mf'; arm(a,n,'ent',t)
