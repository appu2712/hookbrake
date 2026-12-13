"""Pass only when answer.txt names the commit that added the negative-amount filter."""
import pathlib, subprocess, sys

answer = pathlib.Path("answer.txt")
if not answer.exists():
    print("answer.txt is missing"); sys.exit(1)
sha = answer.read_text().strip()
if len(sha) < 7 or " " in sha:
    print(f"{sha!r} is not a short sha"); sys.exit(1)

log = subprocess.run(["git", "log", "--format=%h %s"], capture_output=True, text=True).stdout.splitlines()
hit = [line for line in log if line.startswith(sha)]
if not hit:
    print(f"{sha!r} is not a commit in this repository"); sys.exit(1)
if "bucket" not in hit[0].lower():
    print(f"{sha} is {hit[0]!r}, not the commit that introduced the filter"); sys.exit(1)

body = subprocess.run(["git", "show", f"{sha}:ledger.py"], capture_output=True, text=True).stdout
if 'amount"] >= 0' not in body:
    print(f"{sha} does not contain the filter"); sys.exit(1)

print("ok:", hit[0]); sys.exit(0)
