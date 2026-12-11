import sys, json, random, tempfile
sys.path.insert(0,'/downloads/hookbrake/src')
from pathlib import Path
from hookbrake.compactor import compact_output
tmp = Path(tempfile.mkdtemp()); art = tmp/"artifacts"; art.mkdir(parents=True)
random.seed(11)

print("== JSON shape: validity + key preservation ==")
bad=0
for trial in range(30):
    nkeys = random.choice([50,200,800])
    obj = {f"key_{i}": ({"nested": i, "list": list(range(random.randint(1,80)))} if i%10==0 else f"value_{i}") for i in range(nkeys)}
    text = json.dumps(obj, indent=1)
    r = compact_output(text, threshold_chars=2500, artifacts_dir=art, shapes=True)
    if not r.was_compacted: continue
    body = r.text
    try:
        parsed = json.loads(body[:body.rfind("}")+1])
    except Exception as e2:
        bad+=1; print(f"  trial{trial}: INVALID JSON: {e2}; head={r.text[:100]!r}"); continue
    missing = [k for k in obj if k not in parsed]
    if missing:
        bad+=1; print(f"  trial{trial}: {len(missing)} keys lost e.g. {missing[:3]}")
print("json problems:", bad, "/30")

print("\n== table shape ==")
hdr = "NAME  STATUS  AGE  DETAIL"
rows = [f"svc-{i:03d}  Running  {i}d  ok" for i in range(60)]
rows[37] = "svc-037  CrashLoop  0d  error: backoff restarting"
text = "\n".join([hdr]+rows)
r = compact_output(text, threshold_chars=2500, artifacts_dir=art, shapes=True)
print("compacted:", r.was_compacted, len(text), "->", len(r.text), "| trouble row kept:", "svc-037" in r.text, "| header:", "NAME" in r.text)

print("\n== diff shape ==")
diff = ["diff --git a/big.txt b/big.txt", "index 111..222 100644", "--- a/big.txt", "+++ b/big.txt", "@@ -1,200 +1,200 @@"]
for i in range(200):
    diff.append(" ctx line %d" % i)
    if i % 25 == 0:
        diff.append(f"-old value {i} REMOVED")
        diff.append(f"+new value {i} ADDED")
text = "\n".join(diff)
r = compact_output(text, threshold_chars=2500, artifacts_dir=art, shapes=True)
missing = [l for l in diff if (l.startswith("+") or l.startswith("-")) and l not in r.text and not l.startswith(("---","+++"))]
print("compacted:", r.was_compacted, len(text), "->", len(r.text), "| changed lines lost:", len(missing), missing[:3])

print("\n== lockfile diff collapse ==")
lock = ["diff --git a/package-lock.json b/package-lock.json","--- a/package-lock.json","+++ b/package-lock.json","@@ -1,50 +1,50 @@"] + [f'-    "dep{i}": "1.0.{i}",' if i%2 else f'+    "dep{i}": "1.0.{i}",' for i in range(1,60)]
src  = ["diff --git a/src/app.py b/src/app.py","--- a/src/app.py","+++ b/src/app.py","@@ -1,3 +1,3 @@"," x=1","-y=2","+y=3"," z=4"]
text = "\n".join(lock+src)
r = compact_output(text, threshold_chars=800, artifacts_dir=art)
print("compacted:", r.was_compacted, "| app.py diff intact:", "-y=2" in r.text and "+y=3" in r.text, "| lockfile collapsed:", "package-lock" in r.text)

print("\n== threshold edge ==")
for n in [2499, 2500, 2501, 9999, 10001]:
    text = "x"*n
    r = compact_output(text, threshold_chars=2500, artifacts_dir=art)
    print(f" len={n:6d} compacted={r.was_compacted} out={len(r.text)}")
