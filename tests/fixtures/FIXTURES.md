# Fixture provenance and reproduction

All fixtures are REAL captured tool outputs, sanitized (local paths replaced
with /repo, /venv, /src, /app). No real credentials anywhere: the only
key-shaped string is the obviously fake canary AIzaSyCANARY000000000000000000000000000.

## noisy_pytest_1fail59pass.txt (5,869 chars)
Recorded 2026-11-29 during wrapper pilot work: `python -m pytest
tests/test_blueprints.py -v --tb=long` against a PUBLIC Flask source checkout
with ONE deliberately seeded change: the empty-name guard in
src/flask/blueprints.py removed, making tests/test_blueprints.py::test_empty_name_not_allowed
fail (59 pass, 1 fail). Paths sanitized post-capture. To reproduce: clone
public Flask, remove the `if not name: raise ValueError(...)` guard from
Blueprint setup, run the same pytest command, sanitize paths.

## build_gcc_errors.txt (31,368 chars)
Real `gcc -Wall -Wextra -c broken_build.c -o broken_build.o` (stderr captured),
where broken_build.c is a generated C file: `int main(void) {` + 90 lines
`    undefined_helper_<i>(x<i>);` + `return 0; }`. Path sanitized to /src.
Regenerate with the same generator and command.

## long_traceback.txt (17,330 chars)
Real CPython 3.10 stderr from a generated script: 150 nested functions
`layer_<i>() -> layer_<i-1>()`, the innermost raising
`RuntimeError('deep root cause: database handle invalidated')`. Path sanitized
to /app. Regenerate with the same generator.

## build_gcc_interleaved_canary.txt (31,420 chars)
build_gcc_errors.txt with ONE inserted line at the midpoint:
`export key=AIzaSyCANARY000000000000000000000000000` (fake canary). Insertion
is the only edit; provenance otherwise identical to build_gcc_errors.txt.

