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
# --parts: this machine cannot host the whole gate in one call, so trust the part markers. Every part must match this
# exact tree; a missing or stale part refuses the push just as a failure does.
parts=0
if [ "$1" = "--parts" ]; then parts=1; shift; fi

tree=$(git rev-parse HEAD)
if [ -n "$(git status --porcelain)" ]; then tree="$tree+dirty"; fi
if [ "$parts" = "1" ]; then
  missing=""
  # The count comes from the gate itself, so the wrapper and the gate cannot drift apart. An empty list is a refusal:
  # a loop over nothing leaves `missing` empty and the push would go through having checked no part at all.
  parts_list=$(python3 tools/pregate.py --print-parts) || { echo "[push] refused: the gate could not list its parts"; exit 1; }
  case "$parts_list" in ""|*[!0-9[:space:]]*) echo "[push] refused: the gate listed no usable parts ($parts_list)"; exit 1;; esac
  for n in $parts_list; do
    if [ "$(cat "${TMPDIR:-/tmp}/pregate-part$n.ok" 2>/dev/null)" != "$tree" ]; then missing="$missing $n"; fi
  done
  if [ -n "$missing" ]; then
    echo "[push] refused: no gate part covers this tree ($tree); missing:$missing"; exit 1
  fi
  echo "[push] every part of the gate ran on this exact tree ($tree)"
else
  python3 tools/pregate.py || { echo "[push] refused: the gate failed, nothing was pushed"; exit 1; }
fi

git push "$@"
