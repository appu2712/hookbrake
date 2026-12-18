# Cohort 9 preregistration - the indexed candidate in the strategy list

Written and committed before any file in this cohort is scored. Cohorts 6, 7 and 8 are spent; their verdicts stand.

## Cohort (fixed now)

`tools/make_holdout_cohort9.py`, deterministic, verified by `--check`: four new files in the same four families, fresh
values and line numbers (71/72, window.rs:73:5, Program.cs 27/45/71, running 26 tests).

| File | Characters |
| --- | ---: |
| `holdout9/pytest_tracebacks.txt` | 2,142 |
| `holdout9/jest_failures.txt` | 1,133 |
| `holdout9/dotnet_build_errors.txt` | 1,899 |
| `holdout9/cargo_test_failures.txt` | 1,652 |

## What changed since cohort 8

- `diagnostics-indexed` is in the controller's strategy list, ranked last, and in the comparator arms.
- The loss definition now requires a named route before it treats an index as disclosed: "index of N events" **and** a
  handle. A raw index that says "retrieve by identity" and names nothing is refused. The index the controller builds
  writes the original, names its handle and states that it is an index.
- A decline reason distinguishes three findings that used to share one string: nothing was built, every candidate was
  refused, a candidate was verified but too small.

## The gate (frozen)

1. Preservation, zero tolerance, by `coverage.extraction_coverage`: a place, value, build diagnostic or diff hunk the
   original carried must be shown, counted, or reachable through a named route.
2. No unsafe selection.
3. Noninferior on the total against the best single simple strategy at the same standard.
4. Noninferior on every file.
5. Zero hidden overhead, no added call.
6. Run once. No re-run, no substitutions, no re-scoring after a rule changes.

## How the indexed saving is reported

An indexed saving is a cut in what the model reads, not in what it can still reach. Its ratio is reported on its own
line, labelled as an index, and is never compared with a verbatim render's ratio as if the two measured the same thing.
A stated count is not claimed for it: what it states is what it shows and the handle that reaches the rest.

## Cap and arms

Zero sessions, zero provider tokens, zero spend. Arms per file: `native`, `compactor`, `diagnostics-events`,
`diagnostics-indexed`, then the controller choosing under the declared-class-with-count standard.

## Known limits

- Characters, not tokens; four generated files, one per family.
- The same families as cohorts 6 to 8.
- The index's numbers cannot be compared with any earlier cohort's, because no earlier cohort offered it.
