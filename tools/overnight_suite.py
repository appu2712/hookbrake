"""Run the suite in chunks and record collect + run logs per chunk.

The interpreter is bound to *this* worktree, not to whatever an editable install points at. A virtualenv can carry a
`.pth` entry for another checkout (this one did: an editable install of the original worktree), and a run without an
explicit path then measures the wrong code and reports confident green numbers. So the binding lives here rather than in
the caller's shell, and every chunk's log records the resolved package path that was actually imported.
"""
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PACKAGE = SRC / "hookbrake" / "__init__.py"

if not PACKAGE.is_file():
    raise SystemExit(f"no package at {PACKAGE}; run this from the worktree that owns the code under test")

env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join([str(SRC)] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
env["HB_WORKTREE"] = str(ROOT)

probe = subprocess.run([sys.executable, "-c", "import hookbrake,sys;print(hookbrake.__file__)"],
                       cwd=str(ROOT), env=env, capture_output=True, text=True)
resolved = probe.stdout.strip()
if pathlib.Path(resolved or "/nonexistent").resolve() != PACKAGE.resolve():
    raise SystemExit(f"interpreter resolves hookbrake to {resolved!r}, not {PACKAGE}; refusing to record numbers")

print(f"IMPORTED {resolved}")
if "--probe" in sys.argv:
    raise SystemExit(0)

out = pathlib.Path(sys.argv[1]); out.mkdir(exist_ok=True)
files = sorted(str(f) for f in pathlib.Path("tests").glob("test_*.py"))
chunks = [files[i:i + 25] for i in range(0, len(files), 25)]
assert sum(chunks, []) == files
selected = {int(n) for n in sys.argv[2:] if n.isdigit()} or set(range(len(chunks)))
for i, chunk in enumerate(chunks):
    if i not in selected:
        continue
    for collect in (True, False):
        cmd = [sys.executable, "-m", "pytest", "-q", *(["--collect-only"] if collect else []), *chunk]
        target = out / f"{i:02d}-{'collect' if collect else 'run'}.txt"
        with target.open("w") as log:
            log.write(f"ARGS {' '.join(cmd[1:])}\nIMPORTED {resolved}\n"); log.flush()
            start = time.monotonic()
            try:
                status = subprocess.run(cmd, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
                                        timeout=90).returncode
            except subprocess.TimeoutExpired:
                status = 124
            log.write(f"EXIT {status} RUNTIME {time.monotonic() - start:.2f}s\n")
