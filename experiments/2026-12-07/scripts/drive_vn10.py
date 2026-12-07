import os,sys,subprocess,shutil,json,time,random
ROOT='/tmp/vb'; PY='/tmp/lr/venv-click/bin/python'; CX=os.path.expanduser('~/cx/node_modules/.bin/codex')
PACK='/tmp/flpack/flask-login-werkzeug3'
SEED=PACK+'/seed.tgz'; TASK=ROOT+'/task-flasklogin.md'
HB_NOTE='/tmp/hbf/src'; HB_DIG={'v3dr':'/tmp/hb/src','v3cr':'/tmp/hbc/src'}
NOTE_CMD_TMPL='env HOOKBRAKE_HOME={home} PYTHONPATH='+HB_NOTE+' '+PY+' -c "import sys;from hookbrake.cli import main;sys.argv=[\'hookbrake\',\'style-note\'];sys.exit(main())"'
def sh(c,cwd=None,env=None,**k): return subprocess.run(c,shell=True,cwd=cwd,env=env,capture_output=True,text=True,**k)
def workdir(name):
    d=f'{ROOT}/{name}'; shutil.rmtree(d,ignore_errors=True); os.makedirs(d)
    sh(f'tar xzf {SEED} --strip-components=1 -C {d}')
    sh('git init -q && git config core.autocrlf false && printf "\\n.agents/\\n.codex/\\n.pytest_cache/\\n__pycache__/\\n*.pyc\\n" >> .git/info/exclude && git add -A && git -c user.name=hb -c user.email=hb@example.com commit -q -m baseline',cwd=d)
    return d
def install_digest(d,home,dig):
    src=HB_DIG[dig]
    e2=dict(os.environ); e2['HOOKBRAKE_CODEX_MODE']='full'; e2['PYTHONPATH']=src; e2['HOOKBRAKE_HOME']=home
    r=sh(f'{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hb\',\'install\',\'--codex\'];sys.exit(main())"',cwd=d,env=e2)
    if r.returncode!=0: return 'INSTALL FAILED '+r.stderr[-300:]
    pre=f'HOOKBRAKE_CODEX_MODE=full HOOKBRAKE_HOME={home} PYTHONPATH={src} '
    hp=d+'/.codex/hooks.json'; j=json.load(open(hp))
    for g in j['hooks']['PreToolUse']:
        for h in g['hooks']:
            if 'hookbrake' in h['command'] and 'hook --harness codex' in h['command']:
                h['command']=f'env {pre}{PY} -c "import sys;from hookbrake.cli import main;sys.argv=[\'hookbrake\',\'hook\',\'--harness\',\'codex\'];sys.exit(main())"'
    json.dump(j,open(hp,'w'),indent=2)
    return None
def add_note(d,home):
    os.makedirs(home,exist_ok=True)
    open(home+'/config.toml','w').write('concise_output_note = true\n')
    os.makedirs(d+'/.codex',exist_ok=True)
    hp=d+'/.codex/hooks.json'
    j=json.load(open(hp)) if os.path.exists(hp) else {'hooks':{}}
    j['hooks'].setdefault('SessionStart',[]).append({'matcher':'','hooks':[{'type':'command','command':NOTE_CMD_TMPL.format(home=home)}]})
    json.dump(j,open(hp,'w'),indent=2)
def arm(a,n,tag='vn'):
    name=f'{tag}run-fl-{a}-{n}'
    d=workdir(name); logs=f'{ROOT}/{tag}-fl-{a}-{n}'; os.makedirs(logs,exist_ok=True)
    env=dict(os.environ); env['PATH']='/tmp/vb/venv-fl/bin:'+env['PATH']; env['COLUMNS']='200'
    env['PYTHONPATH']='src:'+HB_DIG[a] if a in HB_DIG else 'src'
    for v in ('HOOKBRAKE_CODEX_MODE','HOOKBRAKE_SOURCE_PASSTHROUGH','HOOKBRAKE_CMD_LOG','HOOKBRAKE_HOME'): env.pop(v,None)
    if a in HB_DIG:
        home=f'{ROOT}/home-vn-{a}-digest'
        err=install_digest(d,home,a)
        if err: print(err,flush=True); return True
        env['HOOKBRAKE_CODEX_MODE']='full'; env['HOOKBRAKE_HOME']=home
        add_note(d,f'{ROOT}/home-vn-{a}-note')
    prompt=open(TASK).read()
    open(f'{logs}/{a}.prompt.txt','w').write(prompt)
    t0=time.time()
    with open(f'{logs}/{a}.jsonl','w') as o, open(f'{logs}/{a}.err.txt','w') as e:
        try: p=subprocess.run([CX,'exec','--json','--trust','--dangerously-bypass-approvals-and-sandbox','--dangerously-bypass-hook-trust','-C',d,'-'],input=prompt,text=True,stdout=o,stderr=e,env=env,timeout=1800); rc=p.returncode
        except subprocess.TimeoutExpired: rc=-999
    open(f'{logs}/{a}.attempts.txt','a').write(f'end exit={rc} seconds={int(time.time()-t0)}\n')
    hp=d+'/.codex/hooks.json'
    if os.path.exists(hp): shutil.copy(hp,f'{logs}/{a}.hooks.json')
    sh(f'git add -A && git -c core.autocrlf=false diff --cached --binary --output={logs}/{a}.patch',cwd=d)
    txt=open(f'{logs}/{a}.jsonl').read()+open(f'{logs}/{a}.err.txt').read()
    print(f'run vn-fl-{a}-{n} exit {rc} {int(time.time()-t0)}s',flush=True)
    return any(s in txt.lower() for s in ('usage limit','usage_limit','rate limit','credits','out of credit','purchase'))
ARMS=['bare','v3dr','v3cr']
ORDER=[]
_r=random.Random('20261206-vn10')
for b in range(1,11):
    o=list(ARMS); _r.shuffle(o); ORDER.append(o)
if __name__=='__main__':
    a,n=sys.argv[1],int(sys.argv[2]); arm(a,n)
