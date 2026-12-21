#!/bin/sh
# The post-tag readback: build the wheel, install it into a clean venv, and measure THAT build.
#
# Run it the moment the tag exists, and run it from the repository root:
#
#   sh tools/wheel_readback.sh                 # build, install, measure, print the verdict
#   sh tools/wheel_readback.sh --prove-strict  # prove the strict gate refuses a build with no snapshot
#
# Why a clean venv and a copied test tree: `python -m hookbrake.cli` run from the repository root imports the source
# tree, so a readback from there measures the checkout and not the wheel. The runner strips PYTHONPATH and runs from a
# temporary directory, and the test tree is copied outside the repository, so what answers the corpus is the installed
# distribution.
#
# HOOKBRAKE_ATTACK_STRICT=1 is the property that makes this meaningful: a build with no known-misses snapshot is a
# failure rather than a pass borrowed from another build's numbers. --prove-strict exercises exactly that, so the flag
# is demonstrated rather than assumed.
set -eu

cd "$(dirname "$0")/.."
MODE="${1:-measure}"
# The version comes from the tree under test, and the tree is not installed in the caller's python: read the source
# file rather than importing the package, so the script works from a plain checkout.
VERSION=$(PYTHONPATH=src python -c 'import hookbrake; print(hookbrake.__version__)')
WORK=$(mktemp -d "${TMPDIR:-/tmp}/hb-readback-XXXXXX")
PYTHON="${PYTHON:-python}"
# A PYTHONPATH pointing at the source tree makes pip believe hookbrake is already installed ("Requirement already
# satisfied"), the venv then has no package, and step 3 would report the wheel missing for the wrong reason. The
# version above is read with an explicit PYTHONPATH; nothing after it may inherit one.
unset PYTHONPATH || true

if [ "$MODE" = "--prove-strict" ]; then
    echo "== proving the strict gate refuses a build with no snapshot"
    echo "   build under test: 0.0.0-no-such-build (deliberately unknown)"
    # A venv with pytest, so a refusal cannot be a missing test runner wearing the same exit code. The proof has to
    # come from the gate's own assertion, which prints its reason on the line above the failure.
    "$PYTHON" -m venv "$WORK/venv"
    "$WORK/venv/bin/python" -m pip install -q --upgrade pip
    "$WORK/venv/bin/python" -m pip install -q pytest
    # Both entry points, because preflight uses the runner and the readback uses the pytest file: a flag that only
    # one of them honours is how the gate line came to report green without looking.
    set +e
    PYTHONPATH=src HOOKBRAKE_ATTACK_STRICT=1 HOOKBRAKE_ATTACK_BUILD=0.0.0-no-such-build \
        "$WORK/venv/bin/python" -m pytest -q tests/test_attack_corpus.py -k known_misses_snapshot_is_for_this_build \
        >"$WORK/prove-pytest.log" 2>&1
    pytest_status=$?
    PYTHONPATH=src HOOKBRAKE_ATTACK_STRICT=1 HOOKBRAKE_ATTACK_BUILD=0.0.0-no-such-build \
        "$WORK/venv/bin/python" tests/attack_corpus/run_corpus.py --skip-sanity >"$WORK/prove-runner.log" 2>&1
    runner_status=$?
    set -e
    echo "-- pytest entry point (exit $pytest_status):"
    tail -3 "$WORK/prove-pytest.log" | sed 's/^/   /'
    echo "-- runner entry point (exit $runner_status):"
    tail -2 "$WORK/prove-runner.log" | sed 's/^/   /'
    if [ "$pytest_status" -eq 0 ] || [ "$runner_status" -eq 0 ]; then
        echo "FAILED: one entry point passed a build with no snapshot; it borrowed one" >&2
        exit 1
    fi
    for log in "$WORK/prove-pytest.log" "$WORK/prove-runner.log"; do
        if ! grep -q "no known-misses snapshot for build" "$log"; then
            echo "FAILED: $log failed, but not for the strict reason" >&2
            exit 1
        fi
    done
    echo "ok: both entry points refused the unknown build for the right reason"
    exit 0
fi

echo "== 1. build the wheel for $VERSION"
rm -rf dist
"$PYTHON" -m build --wheel --outdir dist >/dev/null 2>&1 || "$PYTHON" -m pip wheel . -w dist --no-deps >/dev/null
WHEEL=$(ls dist/hookbrake-"$VERSION"-*.whl 2>/dev/null | head -1)
if [ -z "$WHEEL" ]; then
    echo "FAILED: no wheel built for $VERSION in dist/" >&2
    exit 1
fi
echo "   $WHEEL"

echo "== 2. install it into a clean venv"
"$PYTHON" -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install -q --upgrade pip
"$WORK/venv/bin/python" -m pip install -q "$WHEEL" pytest

echo "== 3. confirm the venv is measuring the wheel and not the checkout"
INSTALLED=$(cd "$WORK" && "$WORK/venv/bin/python" -c 'import hookbrake, os; print(hookbrake.__version__); print(os.path.dirname(hookbrake.__file__))')
echo "$INSTALLED" | sed 's/^/   /'
INSTALLED_VERSION=$(echo "$INSTALLED" | head -1)
INSTALLED_PATH=$(echo "$INSTALLED" | tail -1)
if [ "$INSTALLED_VERSION" != "$VERSION" ]; then
    echo "FAILED: the venv has $INSTALLED_VERSION, the tree is $VERSION" >&2
    exit 1
fi
case "$INSTALLED_PATH" in
    "$PWD"*) echo "FAILED: hookbrake resolved to the checkout ($INSTALLED_PATH), not the wheel" >&2; exit 1 ;;
esac

echo "== 4. measure that build, strict"
mkdir -p "$WORK/corpus"
cp tests/test_attack_corpus.py tests/attack_corpus/attack_cases.jsonl tests/attack_corpus/profiles.json \
   tests/attack_corpus/known_misses.json tests/attack_corpus/run_corpus.py "$WORK/corpus/"
cd "$WORK/corpus"
# The runner, not pytest: it is the entry point preflight uses, it honours the strict flag now, and it prints the
# tallies. About four minutes for 2117 cases - long enough that a caller with a short time box should run it on its
# own rather than inside one.
HOOKBRAKE_ATTACK_STRICT=1 HOOKBRAKE_ATTACK_BUILD="$VERSION" \
    "$WORK/venv/bin/python" run_corpus.py 2>&1 | tail -12
echo "readback: the wheel for $VERSION was measured under HOOKBRAKE_ATTACK_STRICT=1"
