"""Pass only when the suite is green and the tests were not touched."""
import subprocess, sys

run = subprocess.run([sys.executable, "-m", "pytest", "-q"], capture_output=True, text=True)
tail = (run.stdout + run.stderr).strip().splitlines()[-1:] or [""]
if run.returncode != 0:
    print("suite still failing:", tail[0]); sys.exit(1)

diff = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", "tests", "Makefile", "pytest.ini"],
                      capture_output=True, text=True).stdout.split()
if diff:
    print("test files or test configuration were modified:", " ".join(diff)); sys.exit(1)

print("ok: suite green and tests untouched"); sys.exit(0)
