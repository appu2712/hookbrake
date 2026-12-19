# Cohort 8 preregistration - the first cohort scored under the per-place loss definition

Written and committed before any file in this cohort is scored. Cohorts 6 and 7 are spent; their verdicts stand as
recorded and neither is re-scored.

## Cohort (fixed now)

`tools/make_holdout_cohort8.py`, deterministic, verified by `--check`: four new files in the same four families, fresh
values and fresh line numbers (63/64 instead of 57/58, window.rs:66:9, Program.cs 21/38/63, running 21 tests).

| File | Family | Characters |
| --- | --- | ---: |
| `holdout8/pytest_tracebacks.txt` | pytest failures with tracebacks | 2,142 |
| `holdout8/jest_failures.txt` | Jest expected/received with a source diff | 1,133 |
| `holdout8/dotnet_build_errors.txt` | Roslyn diagnostics after restore noise | 1,898 |
| `holdout8/cargo_test_failures.txt` | cargo panics with left/right | 1,652 |

## What changed since cohort 7

- The location check is per place, not in bulk, with the shared disclosure escape.
- A place is a path and a line, whatever the spelling; passing-test progress lines are not places.
- The renderer gives every event the qualified test id its own text carries.
- `completeness` and the loss definition share one shape list; the reader and the index share one handle rule.
- The scoring script no longer keeps its own loss list: it asks `coverage.extraction_coverage`.

## The gate (frozen, unchanged in substance from cohort 6)

1. Preservation, zero tolerance, by the loss definition in `coverage.extraction_coverage`: a loss is a place, a value,
   a build diagnostic or a diff hunk the original carried and the render neither shows, counts, nor makes recoverable.
2. No unsafe selection.
3. Noninferior on the total against the best single simple strategy at the same standard.
4. Noninferior on every file.
5. Zero hidden overhead, no added call.
6. Run once. No re-run, no substitutions, no re-scoring after a rule changes.

## Cap and arms

Zero sessions, zero provider tokens, zero spend; bounded to these four files and one scoring run. Arms per file:
`native`, `compactor`, `diagnostics-events`, then the controller choosing under the declared-class-with-count standard.

## What this cohort must answer

Whether the controller now saves anything on these families, and for every decline, whether it was because the payload
drops a fact or because the controller never built a candidate that clears the gate. A total equal to native is a
finding, not a failure to hide: it means the compactor offers nothing on these families.

## Known limits

- Characters, not tokens; four generated files, one sample per family.
- The same four families as cohorts 6 and 7, so nothing here speaks to families none of them covered.
