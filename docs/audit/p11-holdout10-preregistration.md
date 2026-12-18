# Cohort 10 preregistration - the event-indexed route, scored as a net figure

Written and committed before any file in this cohort is scored. Cohorts 6 to 9 are spent; their verdicts stand.

## Cohort (fixed now)

`tools/make_holdout_cohort10.py`, deterministic, `--check` verified: four new files in the same four families, fresh
values and line numbers (79/80, window.rs:81:11, Program.cs 31/52/79, running 31 tests).

| File | Characters |
| --- | ---: |
| `holdout10/pytest_tracebacks.txt` | 2,143 |
| `holdout10/jest_failures.txt` | 1,133 |
| `holdout10/dotnet_build_errors.txt` | 1,898 |
| `holdout10/cargo_test_failures.txt` | 1,653 |

## What changed since cohort 9

The index candidate now indexes the artifact as well as storing it, and its payload names a bounded read
(`hookbrake retrieve <handle> --event <id>`) rather than the whole-artifact path. The verifier uses that route and checks
it is bounded: an index whose only reader returns the whole original is refused, which is what cohort 9 shipped.

## How this cohort is scored

Two figures per file, both reported:

1. **Gross**, by `tools/p11_eval.py --split cohort10`: the payload against the native original. Comparable with cohorts
   6 to 9 only as a gross.
2. **Net**, by `tools/net_cost.py --cohort 10`: the payload plus the retrieval the file's question needs, against native.
   Three cases: A answers from the payload alone; B one retrieval of the named event; C the whole original.

The gate is the same frozen one. Rules 1 to 6 as in cohort 9. The net figure is the one that decides whether anything
here is a saving.

## What this cohort must answer

Whether the net turns positive on the files where the index is chosen, and if it is positive only in case A, whether
that says the gain depends on the model's question rather than on the file.

## Cap

Zero sessions, zero provider tokens, zero spend. One scoring run and one net run, both local.

## Known limits

- Characters, not tokens.
- The retrieval cost is the bytes of one event block with three context lines, not a model's actual retrieval.
- The same four families as cohorts 6 to 9.
