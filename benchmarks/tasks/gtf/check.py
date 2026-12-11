import pathlib, subprocess, sys

answer = pathlib.Path("answer.txt")
if not answer.exists():
    print("answer.txt is missing"); sys.exit(1)
sha = answer.read_text().strip()
log = subprocess.run(["git", "log", "--format=%h %s"], capture_output=True, text=True).stdout
hit = [line for line in log.splitlines() if line.startswith(sha)]
if not hit:
    print(f"{sha!r} is not a commit in this repository"); sys.exit(1)
subject = hit[0].split(" ", 1)[1]
if "rate" not in subject.lower():
    print(f"{sha} is {subject!r}, not the commit that changed the rate"); sys.exit(1)
print("ok:", hit[0]); sys.exit(0)
