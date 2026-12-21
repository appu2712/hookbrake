import sys, random, tempfile, os, json
sys.path.insert(0,'/downloads/hookbrake/src')
from pathlib import Path
from hookbrake.compactor import compact_output

random.seed(7)
def gen_pytest(npass=300, nfail=3, fail_at=None, id_len=0):
    fail_at = fail_at or sorted(random.sample(range(1,npass), nfail))
    out = ["============================= test session starts =============================",
           "platform linux -- Python 3.10.12, pytest-9.2.0", f"collected {npass} items", ""]
    fails = {}
    for i in range(1, npass+1):
        pad = "x"*id_len
        if i in fail_at:
            name = f"test_case_{i:04d}{pad}"
            out.append(f"tests/test_mod.py::{name} FAILED                     [{int(i/npass*100):3d}%]")
            fails[name] = f"expected_{i}_VALUE_XYZ"
        else:
            out.append(f"tests/test_mod.py::test_case_{i:04d}{pad} PASSED                    [{int(i/npass*100):3d}%]")
    out.append("")
    out.append("=================================== FAILURES ===================================")
    for name, exp in fails.items():
        out += [f"_____________________________ {name} _____________________________", "",
                f"    def {name}():", f">       assert compute() == {exp}",
                f"E       AssertionError: assert 42 == {exp}", "tests/test_mod.py:902: AssertionError", ""]
    out.append("=========================== short test summary info ===========================")
    for name, exp in fails.items():
        out.append(f"FAILED tests/test_mod.py::{name} - AssertionError: assert 42 == {exp}")
    out.append(f"======================== {len(fails)} failed, {npass-len(fails)} passed in 0.14s ========================")
    return "\n".join(out), fails

tmp = Path(tempfile.mkdtemp())
print("== pytest fidelity sweep (threshold 4000) ==")
bad = 0
for trial in range(40):
    npass = random.choice([50,120,300,800])
    nfail = random.choice([1,2,3,5,8,15])
    id_len = random.choice([0,0,20,60])
    text, fails = gen_pytest(npass, nfail, id_len=id_len)
    r = compact_output(text, threshold_chars=4000, artifacts_dir=tmp/"art")
    lost_ids = [n for n in fails if n not in r.text]
    lost_vals = [v for v in fails.values() if v not in r.text]
    cap = min(len(text), 2*4000)
    over = len(r.text) > cap
    if lost_ids or lost_vals or over:
        bad += 1
        print(f"trial{trial} npass={npass} nfail={nfail} idlen={id_len} compacted={r.was_compacted} size={len(r.text)}/{len(text)} cap={cap} over={over} lost_ids={len(lost_ids)} lost_vals={len(lost_vals)}")
        if lost_ids[:2]: print("   e.g. lost id:", lost_ids[:2])
print(f"problems: {bad}/40")

print("\n== does compaction ever grow output? ==")
grow = 0
for trial in range(60):
    n = random.choice([2500, 3000, 5000, 8000, 12000])
    lines = [f"line {i} " + ("E" if i%7==0 else "o")*random.randint(5,80) for i in range(n//20)]
    text = "\n".join(lines)
    r = compact_output(text, threshold_chars=4000, artifacts_dir=tmp/"art")
    if r.was_compacted and len(r.text) >= len(text):
        grow += 1
        print(f"  grew: {len(text)} -> {len(r.text)} strategy={r.strategy}")
print(f"grew in {grow}/60")

print("\n== non-test output fidelity ==")
cases = {
 "python traceback": "Traceback (most recent call last):\n" + "\n".join(f'  File "/app/m{i}.py", line {i}, in f' for i in range(300)) + "\nModuleNotFoundError: No module named 'requests'",
 "npm build": "npm ERR! code ELIFECYCLE\n" + "\n".join(f"info ok {i}" for i in range(400)) + "\nnpm ERR! Failed at the app@1.0.0 build script.\nnpm ERR! This is probably not a problem with npm.",
 "go build": "\n".join(f"./pkg{i}/file.go:{i}: undefined: Foo" for i in range(300)),
 "rust panic": "\n".join(f"   Compiling crate{i} v0.1.0" for i in range(300)) + "\nerror[E0308]: mismatched types\n  --> src/main.rs:10:5\nthread 'main' panicked at 'boom'",
}
for name, text in cases.items():
    r = compact_output(text, threshold_chars=4000, artifacts_dir=tmp/"art")
    key = {"python traceback":"ModuleNotFoundError", "npm build":"npm ERR! Failed", "go build":"undefined: Foo", "rust panic":"E0308"}[name]
    print(f"{name:18s} compacted={r.was_compacted} size={len(text)}->{len(r.text)} key_present={key in r.text}")

print("\n== retrieve fidelity ==")
text = gen_pytest(400, 6)[0]
r = compact_output(text, threshold_chars=4000, artifacts_dir=tmp/"art")
import re
m = re.search(r"retrieve full output: hookbrake retrieve (hb-[0-9a-f]+)", r.text)
print("handle found:", bool(m), m.group(1) if m else None)
if m:
    import subprocess
    env = dict(os.environ, HOOKBRAKE_HOME=str(tmp))
    p = subprocess.run(["/downloads/venv/bin/hookbrake","retrieve",m.group(1)], capture_output=True, text=True, env=env)
    print("retrieve exit:", p.returncode, "byte-identical:", p.stdout == text, "len:", len(p.stdout), len(text))
