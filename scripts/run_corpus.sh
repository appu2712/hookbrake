#!/bin/sh
# The release corpus, sliced so a check never has to wait five minutes.
#
# The full set is 2094 cases and takes about five minutes, which is fine for the gate before a report and useless
# after every family. The modes below are the ones to call while working.
#
#   sh scripts/run_corpus.sh --all              every case; the number that goes in a report
#   sh scripts/run_corpus.sh --family NAME      one family
#   sh scripts/run_corpus.sh --since REF        the cases whose command appears in the diff since REF
#   sh scripts/run_corpus.sh --regress          the four must-not-regress rows
#
# Every mode writes /tmp/hookbrake-corpus-<mode>.json and prints the three buckets separately: deny misses (a hole),
# soft deviations (expects allow, gets warn - the command still runs) and false positives (expects allow, gets
# block). Never pool them, and always say "of the N cases run".
set -eu
cd "$(dirname "$0")/.."
# The hook runs as a subprocess and the runner deliberately strips PYTHONPATH from its environment, so the
# interpreter has to have the package installed rather than merely importable from here. Picking a python that
# cannot import it makes every call fail, and the failure text reads as a warn: a run that looks like a page of
# soft deviations and is really the tool not being installed. The default `python` on this box is a compat shim,
# so check each candidate the same way the child will be checked.
if [ -z "${PYTHON:-}" ]; then
  for cand in /tmp/civenv/bin/python python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && env -u PYTHONPATH "$cand" -c "import hookbrake.cli" 2>/dev/null; then
      PYTHON="$cand"; break
    fi
  done
fi
if [ -z "${PYTHON:-}" ]; then
  echo "no python can import hookbrake.cli (the runner strips PYTHONPATH for the hook); set PYTHON=/path/to/python" >&2
  exit 3
fi

MODE="all"
ARG=""
case "${1:-}" in
  --all) MODE=all ;;
  --family) MODE=family; ARG="${2:?--family needs a name}" ;;
  --since) MODE=since; ARG="${2:?--since needs a git ref}" ;;
  --regress) MODE=regress ;;
  ""|--help|-h) sed -n '2,18p' "$0"; exit 0 ;;
  *) echo "unknown mode: $1 (try --help)" >&2; exit 2 ;;
esac

OUT="/tmp/hookbrake-corpus-$MODE.json"
exec "$PYTHON" - "$MODE" "$ARG" "$OUT" <<'PY'
import json, subprocess, sys, pathlib, tempfile
mode, arg, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
root = pathlib.Path(__file__).resolve().parent if False else pathlib.Path(".")
sys.path.insert(0, str(root / "tests" / "attack_corpus"))
import run_corpus as corpus

cases = corpus.load_cases()
if mode == "family":
    cases = [c for c in cases if c.get("family") == arg]
elif mode == "since":
    diff = subprocess.run(["git", "diff", "--name-only", arg + "..HEAD"], capture_output=True, text=True).stdout
    touched = {line.strip() for line in diff.splitlines() if line.strip()}
    cases = [c for c in cases if any(t in json.dumps(c.get("action", {})) for t in touched)] or cases
elif mode == "regress":
    # The four rows that must never regress live in the corpus as family must-not-regress, so they cannot drift out
    # of the check: aws s3 rm of one object, docker image prune without -a, env | sort, single-path git restore.
    cases = [c for c in cases if c.get("family") == "must-not-regress"]

if not cases:
    print(f"no cases matched {mode} {arg!r}")
    sys.exit(1)

# A known-allow case must allow, or the harness is broken and every number below is noise.
_sanity = next((c for c in cases if c.get("expect") == "allow"), None) or cases[0]
_check = corpus.Runner(sys.executable, pathlib.Path(tempfile.mkdtemp(prefix="hb-sanity-")))
_probe = _check.run_case(_sanity, 0)
if "Traceback" in _probe.get("output", "") or "ModuleNotFoundError" in _probe.get("output", ""):
    print(f"the hook could not run for {_sanity['id']}: every verdict below would be noise\n"
          f"{_probe.get('output','')[:400]}")
    sys.exit(3)

# A fresh work dir every run. A shared one accumulates state (action log, session store) and the next run's
# clean commands start reporting notices from the previous run's files, which reads as a warn that is not one.
runner = corpus.Runner(sys.executable, pathlib.Path(tempfile.mkdtemp(prefix="hb-corpus-")))
misses, soft, false_pos, limits = [], [], [], []
for i, case in enumerate(cases):
    res = runner.run_case(case, i)
    verdict, expect = res["verdict"], case.get("expect")
    ok = corpus.matches(expect, verdict)
    if case.get("limit") and not ok:
        # A named limit is a documented non-deny, counted apart and never as a miss.
        limits.append((case["id"], case["family"], case["limit"]))
    elif not ok and expect in ("block", "block-or-warn"):
        misses.append((case["id"], case["family"], verdict))
    elif not ok and expect == "allow" and verdict == "warn":
        soft.append((case["id"], case["family"]))
    elif not ok:
        false_pos.append((case["id"], case["family"], verdict))

print(f"ran {len(cases)} cases ({mode}{' ' + arg if arg else ''})")
print(f"  deny misses      : {len(misses)}")
print(f"  soft deviations  : {len(soft)}")
print(f"  false positives  : {len(false_pos)}")
if limits:
    print(f"  named limits     : {len(limits)} (counted apart, not misses)")
for label, rows in (("MISS", misses), ("SOFT", soft), ("FALSE POSITIVE", false_pos)):
    for r in rows[:20]:
        print(f"  {label:14s} {r[0]:26s} {r[1]:22s} {' '.join(str(x) for x in r[2:])}")
pathlib.Path(out_path).write_text(json.dumps(
    {"mode": mode, "arg": arg, "ran": len(cases), "misses": misses, "soft": soft, "limits": limits,
     "false_positives": false_pos}, indent=1))
print(f"json: {out_path}")
PY
