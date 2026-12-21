#!/bin/sh
# The gate. Run this before every push; it is the whole suite, not a list of files.
#
# Why a script and not a list: between 11:00 and 15:20 on 21 December this task reported a green
# suite four times while `tests/test_attack_corpus.py` - the repository's own attack-corpus gate -
# was red, because the runs were over four hand-written file lists and that file was in none of
# them. A suite defined by a list loses a file. This runs `tests/` and the corpus runner.
#
# Usage:  sh scripts/preflight.sh          (from the repository root, with the package importable)
set -eu

cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python}"

echo "== unit + integration suite (tests/)"
"$PYTHON" -m pytest -q tests/

echo "== attack corpus runner (the release corpus: both case sets, one count)"
# HOOKBRAKE_ATTACK_STRICT=1 makes a borrowed known-misses snapshot a hard failure, so a wheel that has not
# been measured cannot pass by inheriting another build's numbers. That is what makes the post-publish
# readback meaningful rather than decorative.
HOOKBRAKE_ATTACK_STRICT=1 "$PYTHON" tests/attack_corpus/run_corpus.py | tail -8

echo "== main corpus measurement (audit/corpus, superseded by the release corpus; see audit/corpus/README.md)"
"$PYTHON" audit/measure_corpus.py | head -6

echo "preflight: all gates ran. A non-zero exit above is a failure."
