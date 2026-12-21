#!/usr/bin/env sh
# Run the suite with `rm` and `mv` shimmed, so any test that executes a destructive payload names itself.
#
# Why: a test that checks a guard verdict by wrapping the command becomes the attack the moment the rule
# under test regresses. Three `rm: cannot remove '/bin': Permission denied` lines appeared during a commit
# on 21 December and nothing in the suite accounted for them; this is the instrument that would have said
# which caller, in one run. `tests/test_no_test_executes_its_payload.py` is the static guard; this is the
# dynamic one, and it catches the shapes the static scan cannot resolve (a list built at runtime, a
# command read from a file).
#
# Usage:  PYTHON=.venv/bin/python sh scripts/no_payload_execution.sh          # whole suite
#         PYTHON=.venv/bin/python sh scripts/no_payload_execution.sh tests/test_firewall.py
# A non-empty log at the end means something executed a destructive payload: the log names its argv, its
# cwd and its parent's full cmdline.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SHIM_DIR=$(mktemp -d)
LOG=${SHIM_LOG:-"$SHIM_DIR/executed.log"}
: > "$LOG"

make_shim() {
    name=$1
    cat > "$SHIM_DIR/$name" <<'PY'
#!/usr/bin/env python3
import json, os, sys
log = os.environ.get("SHIM_LOG", "/dev/stdout")
try:
    parent = open("/proc/%d/cmdline" % os.getppid(), "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
except Exception:
    parent = "?"
with open(log, "a") as f:
    f.write(json.dumps({"tool": os.path.basename(sys.argv[0]), "argv": sys.argv[1:],
                        "cwd": os.getcwd(), "parent": parent[:600]}) + "\n")
sys.stderr.write("shim: %s intercepted\n" % os.path.basename(sys.argv[0]))
sys.exit(1)
PY
    chmod +x "$SHIM_DIR/$name"
}
make_shim rm
make_shim mv

set +e
PYTHON=${PYTHON:-python3}
SHIM_LOG="$LOG" PATH="$SHIM_DIR:$PATH" PYTHONPATH="$ROOT/src" \
    "$PYTHON" -m pytest -q -p no:randomly "$@" ${TESTS:-tests/}
status=$?
set -e

if [ -s "$LOG" ]; then
    printf '\nEXECUTED PAYLOADS (each line is a caller that ran rm or mv):\n'
    cat "$LOG"
    printf '\nConvert those tests to decision-path assertions, or mark the line\n'
    printf '  # executes-on-purpose: <the disposable tree it runs in>\n'
    exit 3
fi
printf 'no destructive payload was executed by the suite\n'
exit $status
