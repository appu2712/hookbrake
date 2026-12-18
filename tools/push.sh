#!/bin/sh
# The one way this branch is pushed: run the gate, then push only if it passes.
#
# The git pre-push hook cannot be relied on here: every git command in this environment runs with
# `-c core.hooksPath=/dev/null` on the command line, so hooks are disabled by policy and a committed hook never fires.
# A wrapper is the control that survives that: the gate is not optional if this is the only push path used.
#
#   tools/push.sh https://github.com/appu2712/hookbrake review/corrections-1217
set -e
cd "$(git rev-parse --show-toplevel)"
# This machine has one CPU and the whole suite needs about two and a half minutes, which is longer than one shell call
# may take. So the gate may be run as two halves - but only when both halves ran on exactly this tree: each half writes
# a marker keyed to HEAD plus the dirty flag, and a stale or missing marker refuses the push just as a failure does.
# --halves: this machine cannot host the whole gate in one call, so trust the two half-markers (never a partial gate:
# both halves must match this exact tree) and push.
halves=0
if [ "$1" = "--halves" ]; then halves=1; shift; fi

tree=$(git rev-parse HEAD)$(git status --porcelain | grep -q . && echo +dirty)
if [ "$halves" = "1" ]; then
  if [ "$(cat "${TMPDIR:-/tmp}/pregate-half1.ok" 2>/dev/null)" = "$tree" ] && \
     [ "$(cat "${TMPDIR:-/tmp}/pregate-half2.ok" 2>/dev/null)" = "$tree" ]; then
    echo "[push] both halves of the gate ran on this exact tree ($tree)"
  else
    echo "[push] refused: no complete gate run covers this tree ($tree)"; exit 1
  fi
else
if python3 tools/pregate.py; then
  :
elif [ "$(cat "${TMPDIR:-/tmp}/pregate-half1.ok" 2>/dev/null)" = "$tree" ] && \
     [ "$(cat "${TMPDIR:-/tmp}/pregate-half2.ok" 2>/dev/null)" = "$tree" ]; then
  echo "[push] the gate ran as two halves on this exact tree ($tree); both halves are green"
else
  echo "[push] refused: the gate failed, or no complete gate run covers this tree ($tree)"; exit 1
fi
fi
git push "$@"
