"""Pass only when answer.txt holds exactly the orders that were charged more than once."""
import json, pathlib, sys
from collections import Counter

want = ["ord-0473", "ord-0611", "ord-0982"]
answer = pathlib.Path("answer.txt")
if not answer.exists():
    print("answer.txt is missing"); sys.exit(1)
got = [line.strip() for line in answer.read_text().split() if line.strip()]
if got != want:
    print(f"got {got}, want {want}"); sys.exit(1)

# Cross-check the answer against the data itself, so a lucky guess cannot pass.
charged = Counter()
for line in pathlib.Path("data/export.jsonl").read_text().splitlines():
    if not line.strip():
        continue
    rec = json.loads(line)
    if rec.get("provider_status") == "charged":
        charged[rec["order_id"]] += 1
truth = sorted(k for k, v in charged.items() if v > 1)
if truth != want:
    print(f"the fixture data changed: {truth} != {want}"); sys.exit(1)
print("ok: three double-charged orders"); sys.exit(0)
