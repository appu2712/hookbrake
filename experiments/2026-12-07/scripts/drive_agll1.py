import os,sys,subprocess,shutil,json,time
ROOT='/tmp/lr'; AGY='/tmp/agybin/agy'
def sh(c,cwd=None,env=None,**k): return subprocess.run(c,shell=True,cwd=cwd,env=env,capture_output=True,text=True,**k)
TASKS={'ll':{'seed':'/tmp/ent/massfail-seed.tgz','task':'/tmp/lr/ll-task.md','pypath':'src'},'lh':{'seed':'/tmp/ent/longhaul-seed.tgz','task':'/tmp/ent/longhaul-task.md','pypath':'src'}}
def arm(a,n,tag='agll1',task='ll'):
    T=TASKS[task]
    d=f'{ROOT}/{tag}run-{task}-{a}-{n}'; shutil.rmtree(d,ignore_errors=True); os.makedirs(d)
    logs=f'{ROOT}/{tag}-{task}-{a}-{n}'; os.makedirs(logs,exist_ok=True)
    sh(f'tar xzf '+T['seed']+f' --strip-components=1 -C {d}')
    sh('git init -q && git config core.autocrlf false && printf "\\n.agents/\\n.gemini/\\n.pytest_cache/\\n__pycache__/\\n*.pyc\\n" >> .git/info/exclude && git add -A && git -c user.name=hb -c user.email=hb@example.com commit -q -m baseline',cwd=d)
    env=dict(os.environ); env['PYTHONPATH']=T['pypath']; env['PATH']='/tmp/ent/venv-click/bin:'+env['PATH']; env['COLUMNS']='200'
    gl=f'{ROOT}/guard-fires.log'; cl=f'{ROOT}/cmd-log.jsonl'
    for f in (gl,cl):
        if os.path.exists(f): os.remove(f)
    if a=='v3b':
        e2=dict(env); e2['HOOKBRAKE_CODEX_MODE']='full'
        r=sh(f"{ROOT}/venv/bin/python -c \"import sys;from hookbrake.cli import main;sys.argv=['hb','install','--antigravity'];sys.exit(main())\"",cwd=d,env=e2)
        if r.returncode!=0: print('INSTALL FAILED',r.stderr[-400:],flush=True); return True
        hp=d+'/.agents/hooks.json'; j=json.load(open(hp))
        for grp in j['hookbrake']['PreToolUse']:
            for h in grp['hooks']:
                h['command']=f'env HOOKBRAKE_CODEX_MODE=full HOOKBRAKE_GUARD_LOG={gl} HOOKBRAKE_CMD_LOG={cl} '+h['command']
        json.dump(j,open(hp,'w'),indent=2)
        env['HOOKBRAKE_CODEX_MODE']='full'; env['HOOKBRAKE_CMD_LOG']=cl
    prompt=open(T['task']).read()
    open(f'{logs}/{a}.prompt.txt','w').write(prompt)
    t0=time.time()
    try:
        r=subprocess.run([AGY,'--output-format','json','--model','gemini-4-hydrogen','--effort','high','--dangerously-skip-permissions','--mode=accept-edits','--print-timeout','1500s','--print='+prompt],cwd=d,env=env,capture_output=True,text=True,timeout=1560); rc=r.returncode
        open(f'{logs}/{a}.json','w').write(r.stdout); open(f'{logs}/{a}.err.txt','w').write(r.stderr)
    except subprocess.TimeoutExpired: rc=-999
    open(f'{logs}/{a}.attempts.txt','a').write(f'end exit={rc} seconds={int(time.time()-t0)}\n')
    for f,dst in ((cl,f'{a}.cmds.jsonl'),(gl,f'{a}.guard-fires.txt')):
        if os.path.exists(f): shutil.copy(f,f'{logs}/{dst}')
    sh(f'git add -A && git -c core.autocrlf=false diff --cached --binary --output={logs}/{a}.patch',cwd=d)
    txt=open(f'{logs}/{a}.json').read() if os.path.exists(f'{logs}/{a}.json') else ''
    print(f'run agf4-{task}-{a}-{n} exit {rc} {int(time.time()-t0)}s',flush=True)
    return any(s in txt.lower() for s in ('usage limit','usage_limit','rate limit','credits','out of credit','purchase'))
if __name__=='__main__':
    a,n=sys.argv[1],int(sys.argv[2]); t=sys.argv[3] if len(sys.argv)>3 else 'll'; arm(a,n,'agll1',t)
