import os,sys,subprocess,shutil,json,time,random
ROOT='/tmp/v41b'; PY='/tmp/lr/venv-dep/bin/python'; CX=os.path.expanduser('~/cx/node_modules/.bin/codex')
PACKS={'tsr':'/tmp/lr/tsr/fixture','rbf':'/tmp/lr/rbf/fixture'}
HB_SRC='/tmp/hbv41/src'
def sh(c,cwd=None,env=None,**k): return subprocess.run(c,shell=True,cwd=cwd,env=env,capture_output=True,text=True,**k)
def workdir(name,task):
    pack=PACKS[task]
    d=f'{ROOT}/{name}'; shutil.rmtree(d,ignore_errors=True); os.makedirs(d)
    sh(f'tar xzf {pack}/seed.tgz --strip-components=1 -C {d}')
    if task=='tsr': sh(f'tar xzf {pack}/nm-template.tar.gz -C {d}')
    excl='\\nnode_modules/\\ndist/\\ncoverage/\\n.agents/\\n.codex/\\n' if task=='tsr' else '\\n.agents/\\n.codex/\\n'
    sh(f'git init -q && git config core.autocrlf false && printf "{excl}" >> .git/info/exclude && git add -A && git -c user.name=hb -c user.email=hb@example.com commit -q -m baseline',cwd=d)
    return d
def install_v4(d,home):
    e2=dict(os.environ); e2['HOOKBRAKE_CODEX_MODE']='full'; e2['PYTHONPATH']=HB_SRC; e2['HOOKBRAKE_HOME']=home
    r=sh(f'{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hb\',\'install\',\'--codex\'];sys.exit(main())"',cwd=d,env=e2)
    if r.returncode!=0: return 'INSTALL FAILED '+r.stderr[-300:]
    pre=f'HOOKBRAKE_CODEX_MODE=full HOOKBRAKE_HOME={home} PYTHONPATH={HB_SRC} HOOKBRAKE_WRAP_MODE=stream HOOKBRAKE_COMPACT_THRESHOLD_CHARS=12000 '
    hp=d+'/.codex/hooks.json'; j=json.load(open(hp))
    for g in j['hooks']['PreToolUse']:
        for h in g['hooks']:
            if 'hookbrake' in h['command'] and 'hook --harness codex' in h['command']:
                h['command']=f'env {pre}{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hookbrake\',\'hook\',\'--harness\',\'codex\'];sys.exit(main())"'
    json.dump(j,open(hp,'w'),indent=2)
    return None
def arm(a,n,task,tag='dp'):
    name=f'{tag}run-{task}-{a}-{n}'
    d=workdir(name,task); logs=f'{ROOT}/{tag}-{task}-{a}-{n}'; os.makedirs(logs,exist_ok=True)
    env=dict(os.environ); env['COLUMNS']='200'
    env['CARGO_HOME']='/tmp/lr/rust/cargo'; env['RUSTUP_HOME']='/tmp/lr/rust/rustup'; env['CARGO_NET_OFFLINE']='true'
    env['PATH']='/tmp/lr/rust/cargo/bin:'+env['PATH']
    env['PYTHONPATH']=HB_SRC
    for v in ('HOOKBRAKE_CODEX_MODE','HOOKBRAKE_SOURCE_PASSTHROUGH','HOOKBRAKE_CMD_LOG','HOOKBRAKE_HOME','HOOKBRAKE_NO_AUTOWRAP','HOOKBRAKE_COMPACT_THRESHOLD_CHARS','HOOKBRAKE_WRAP_MODE'): env.pop(v,None)
    home=f'{ROOT}/home-dp-{a}'
    err=install_v4(d,home)
    if err: print(err,flush=True); return True
    env['HOOKBRAKE_CODEX_MODE']='full'; env['HOOKBRAKE_HOME']=home
    env['HOOKBRAKE_WRAP_MODE']='stream'; env['HOOKBRAKE_COMPACT_THRESHOLD_CHARS']='12000'
    prompt=open(PACKS[task]+'/task.md').read()
    open(f'{logs}/{a}.prompt.txt','w').write(prompt)
    t0=time.time()
    with open(f'{logs}/{a}.jsonl','w') as o, open(f'{logs}/{a}.err.txt','w') as e:
        try: p=subprocess.run([CX,'exec','--json','--trust','--dangerously-bypass-approvals-and-sandbox','--dangerously-bypass-hook-trust','-C',d,'-'],input=prompt,text=True,stdout=o,stderr=e,env=env,timeout=1800); rc=p.returncode
        except subprocess.TimeoutExpired: rc=-999
    open(f'{logs}/{a}.attempts.txt','a').write(f'end exit={rc} seconds={int(time.time()-t0)}\n')
    hp=d+'/.codex/hooks.json'
    if os.path.exists(hp): shutil.copy(hp,f'{logs}/{a}.hooks.json')
    sh(f'git add -A && git -c core.autocrlf=false diff --cached --output={logs}/{a}.patch',cwd=d)
    txt=open(f'{logs}/{a}.jsonl').read()+open(f'{logs}/{a}.err.txt').read()
    print(f'run {tag}-{task}-{a}-{n} exit {rc} {int(time.time()-t0)}s',flush=True)
    return any(s in txt.lower() for s in ('usage limit','usage_limit','rate limit','credits','out of credit','purchase'))
ARMS=['v41s']
ORDER=[]
_r=random.Random('20261207-v41')
for b in range(1,11):
    o=list(ARMS); _r.shuffle(o); ORDER.append(o)
