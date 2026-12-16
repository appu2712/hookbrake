import pathlib, subprocess, sys, time
out=pathlib.Path(sys.argv[1]); out.mkdir(exist_ok=True)
files=sorted(str(f) for f in pathlib.Path('tests').glob('test_*.py'))
chunks=[files[i:i+25] for i in range(0,len(files),25)]
assert sum(chunks,[])==files
selected = {int(n) for n in sys.argv[2:]} or set(range(len(chunks)))
for i,chunk in enumerate(chunks):
    if i not in selected:
        continue
    for collect in (True,False):
        cmd=[sys.executable,'-m','pytest','-q',*(['--collect-only'] if collect else []),*chunk]
        target=out/f'{i:02d}-{"collect" if collect else "run"}.txt'
        with target.open('w') as log:
            log.write('ARGS '+' '.join(cmd[1:])+'\n'); log.flush(); start=time.monotonic()
            try: status=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,timeout=90).returncode
            except subprocess.TimeoutExpired: status=124
            log.write(f'EXIT {status} RUNTIME {time.monotonic()-start:.2f}s\n')
