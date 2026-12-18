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
python3 tools/pregate.py || { echo "[push] refused: the gate failed, nothing was pushed"; exit 1; }
git push "$@"
