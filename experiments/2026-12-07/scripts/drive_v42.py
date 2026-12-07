import os,sys,subprocess,shutil,json,time,random
ROOT='/tmp/v42'; PY='/tmp/lr/venv-dep/bin/python'; CX=os.path.expanduser('~/cx/node_modules/.bin/codex')
PACK='/tmp/lr/rbf/fixture'
HB_SKELETON='/tmp/hbe/src'   # only to generate hooks.json skeleton via install
HB_V41='/tmp/hbv41/src'      # v41s arm full stack
HINT=('For long-running build or test commands (cargo build, cargo test, npm test, npx jest), '
      'pass yield_time_ms 30000 in the exec call so the command finishes inline; '
      'otherwise Codex returns a session after 10 seconds and you must spend extra calls polling with write_stdin.')
def sh(c,cwd=None,env=None,**k): return subprocess.run(c,shell=True,cwd=cwd,env=env,capture_output=True,text=True,**k)
def workdir(name):
    d=f'{ROOT}/{name}'; shutil.rmtree(d,ignore_errors=True); os.makedirs(d)
    sh(f'tar xzf {PACK}/seed.tgz --strip-components=1 -C {d}')
    sh('git init -q && git config core.autocrlf false && printf "\\n.agents/\\n.codex/\\n" >> .git/info/exclude && git add -A && git -c user.name=hb -c user.email=hb@example.com commit -q -m baseline',cwd=d)
    return d
def _skeleton(d,home,src):
    e2=dict(os.environ); e2['HOOKBRAKE_CODEX_MODE']='full'; e2['PYTHONPATH']=src; e2['HOOKBRAKE_HOME']=home
    r=sh(f'{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hb\',\'install\',\'--codex\'];sys.exit(main())"',cwd=d,env=e2)
    if r.returncode!=0: return 'INSTALL FAILED '+r.stderr[-300:]
    return None
def _rewrite_pretool(d,fn):
    hp=d+'/.codex/hooks.json'; j=json.load(open(hp)); n=0
    for g in j['hooks']['PreToolUse']:
        for h in g['hooks']:
            if 'hookbrake' in h['command'] and 'hook --harness codex' in h['command']:
                h['command']=fn(h['command']); n+=1
    if n==0: return 'HOOK REWRITE FAILED: no hookbrake entry'
    json.dump(j,open(hp,'w'),indent=2)
    return None
def install_v41(d,home):
    err=_skeleton(d,home,HB_V41)
    if err: return err
    pre=f'HOOKBRAKE_CODEX_MODE=full HOOKBRAKE_HOME={home} PYTHONPATH={HB_V41} HOOKBRAKE_WRAP_MODE=stream HOOKBRAKE_COMPACT_THRESHOLD_CHARS=12000 '
    return _rewrite_pretool(d,lambda c: f'env {pre}{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hookbrake\',\'hook\',\'--harness\',\'codex\'];sys.exit(main())"')
def install_yhint(d,home):
    err=_skeleton(d,home,HB_SKELETON)
    if err: return err
    payload=json.dumps({'hookSpecificOutput':{'hookEventName':'PreToolUse','additionalContext':HINT}})
    inner=f"import sys,json;sys.stdin.read();print({json.dumps(payload)})"
    return _rewrite_pretool(d,lambda c: f"python3 -c {json.dumps(inner)}")
def arm(a,n,tag='dp'):
    name=f'{tag}run-rbf-{a}-{n}'
    d=workdir(name); logs=f'{ROOT}/{tag}-rbf-{a}-{n}'; os.makedirs(logs,exist_ok=True)
    env=dict(os.environ); env['COLUMNS']='200'
    env['CARGO_HOME']='/tmp/lr/rust/cargo'; env['RUSTUP_HOME']='/tmp/lr/rust/rustup'; env['CARGO_NET_OFFLINE']='true'
    env['PATH']='/tmp/lr/rust/cargo/bin:'+env['PATH']
    for v in ('PYTHONPATH','HOOKBRAKE_CODEX_MODE','HOOKBRAKE_SOURCE_PASSTHROUGH','HOOKBRAKE_CMD_LOG','HOOKBRAKE_HOME','HOOKBRAKE_NO_AUTOWRAP','HOOKBRAKE_COMPACT_THRESHOLD_CHARS','HOOKBRAKE_WRAP_MODE'): env.pop(v,None)
    if a=='v41s':
        home=f'{ROOT}/home-dp-{a}'
        err=install_v41(d,home)
        if err: print(err,flush=True); return True
        env['HOOKBRAKE_CODEX_MODE']='full'; env['HOOKBRAKE_HOME']=home
        env['HOOKBRAKE_WRAP_MODE']='stream'; env['HOOKBRAKE_COMPACT_THRESHOLD_CHARS']='12000'
        env['PYTHONPATH']=HB_V41
    elif a=='yhint':
        home=f'{ROOT}/home-dp-{a}'
        err=install_yhint(d,home)
        if err: print(err,flush=True); return True
    prompt=open(PACK+'/task.md').read()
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
    print(f'run {tag}-rbf-{a}-{n} exit {rc} {int(time.time()-t0)}s',flush=True)
    return any(s in txt.lower() for s in ('usage limit','usage_limit','rate limit','credits','out of credit','purchase'))
ARMS=['bare','v41s','yhint']
ORDER=[]
_r=random.Random('20261207-v42')
for b in range(1,6):
    o=list(ARMS); _r.shuffle(o); ORDER.append(o)
