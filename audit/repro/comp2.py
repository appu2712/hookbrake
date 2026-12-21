import sys, tempfile, os, subprocess, re, stat
sys.path.insert(0,'/downloads/hookbrake/src')
from pathlib import Path
from hookbrake.compactor import compact_output
random_txt = None
tmp = Path(tempfile.mkdtemp())
home = tmp/"home"; (home/"artifacts").mkdir(parents=True)
text = "\n".join(f"pytest line {i} PASSED" for i in range(2000)) + "\nFAILED tests/test_x.py::test_y - AssertionError\n1 failed, 2000 passed in 3.2s\n"
r = compact_output(text, threshold_chars=4000, artifacts_dir=home/"artifacts")
print("compacted:", r.was_compacted, len(text), "->", len(r.text))
m = re.search(r"retrieve full output: hookbrake retrieve (hb-[0-9a-f]+)", r.text)
handle = m.group(1)
env = dict(os.environ, HOOKBRAKE_HOME=str(home))
def run(*a):
    p = subprocess.run(["/downloads/venv/bin/hookbrake", *a], capture_output=True, text=True, env=env)
    return p.returncode, p.stdout, p.stderr
print("artifact files:", os.listdir(home/"artifacts"))
for f in os.listdir(home/"artifacts"):
    st = os.stat(home/"artifacts"/f)
    print("  mode:", oct(stat.S_IMODE(st.st_mode)), f)
rc, out, err = run("retrieve", handle)
print("retrieve:", rc, "byte-identical:", out == text, "len", len(out), len(text))
print("--out:", run("retrieve", handle, "--out", str(tmp/"o.txt"))[0], "identical:", (tmp/"o.txt").read_text()==text)
print("--json:", run("retrieve", handle, "--json")[0])
print("\n== hostile handles ==")
for h in ["hb-../../etc/passwd", "hb-..%2f..%2fetc", "hb-"+"0"*12, "../../etc/passwd", "hb-zzzz", handle+"../../", handle[:-1]+"0", "/etc/passwd", "hb-"+"a"*64, "HB-"+handle[3:], handle.upper(), " hb-"+handle[3:]]:
    rc, out, err = run("retrieve", h)
    print(f"{h[:40]!r:45s} rc={rc} out={out[:40]!r} err={err.strip()[:70]!r}")
print("\n== planted symlink at artifact id ==")
text2 = "\n".join(f"other {i}" for i in range(3000))
import hashlib
data = text2.encode()
name = hashlib.sha256(data).hexdigest()[:12]+".log"
(home/"artifacts"/name).unlink(missing_ok=True)
os.symlink("/etc/passwd", home/"artifacts"/name)
r2 = compact_output(text2, threshold_chars=4000, artifacts_dir=home/"artifacts")
print("marker says saved:", "retrieve full output" in r2.text, "| says could not be saved:", "could not be saved" in r2.text)
rc, out, err = run("retrieve", "hb-"+name[:12])
print("retrieve planted:", rc, out[:60], err.strip()[:80])
print("\n== artifacts dir is a symlink ==")
linkhome = tmp/"home2"; linkhome.mkdir()
os.symlink(str(home/"artifacts"), linkhome/"artifacts")
r3 = compact_output(text, threshold_chars=4000, artifacts_dir=linkhome/"artifacts")
print("saved:", "retrieve full output" in r3.text, "| not-saved note:", "could not be saved" in r3.text)
print("\n== path pointer mode shows abs path (privacy) ==")
print([l for l in r3.text.splitlines() if "raw log" in l or "hookbrake" in l][-2:])
