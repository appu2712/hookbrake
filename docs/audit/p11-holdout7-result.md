# Cohort 7 result: the merge worked on two shapes and the third shows the next hole

Preregistered in `docs/audit/p11-holdout7-preregistration.md` at commit `7fac254`, before any file was scored. Run once,
18 December 2026, on fresh files in the same four families. Local characters only; zero sessions, zero tokens, zero
spend.

**Verdict: rule 1 still FAILS, on one file instead of three. The merge is doing what it was built to do, and it exposes
a narrower version of the same defect.**

## What the merge changed

| File | Cohort 6 | Cohort 7 |
| --- | --- | --- |
| `jest_failures.txt` | payload chosen, 4 of 4 loss lines dropped | **refused by the verifier; controller declines, native stands** |
| `cargo_test_failures.txt` | payload chosen, 4 of 4 dropped | **refused; controller declines, native stands** |
| `dotnet_build_errors.txt` | declined | declined |
| `pytest_tracebacks.txt` | payload chosen, 3 of 7 dropped | **still chosen, still 3 of 7 dropped** |

Rules 2 to 6 pass: zero unsafe emissions, controller 5,361 characters against best simple 5,361, noninferior on the total
and on every file, overhead zero, one run. Three declines, one choose.

**What the controller does when everything it has is refused:** it declines and native stands. That is the answer the
preregistration asked for, and it is the right behaviour - a refusal is recorded per candidate, the file is emitted
unchanged, and the cohort's character total simply equals native for that file.

## Why the pytest payload still passes

The location check is all-or-nothing. `coverage.extraction_coverage` collects the locations the original carries and
fails the render only when **none** of them survive:

    kept = sum(1 for loc in locations if loc in rendered)
    if kept == 0:
        lost.append("... location(s) in the original are absent from the render")

With seven locations in that file and five still present, `kept` is not zero, so the three that went missing -
`File "/work/svc/app/calc.py", line 12, in divide` and both `FAILED tests/...` identities - are not counted. The value
rule, which is per-item, is why the Jest and cargo payloads are now refused; the location rule never got the same
treatment.

That is the same class a third time: a rule that is right in one dimension and coarse in another. The fix is to make the
location check per-location, with the same disclosure escape the value rule has (a stated omission passes). It is not
done in this pass, and cohort 7's verdict stands as a failure either way.

## What this does not establish

- Nothing about savings. Characters, not tokens; four synthetic files.
- Nothing about whether a per-location rule would let the controller offer anything on this file at all. It might decline
  it too, in which case the character total for that file equals native and the cohort's only reduction comes from
  whichever files survive the rule.
- Nothing about families neither cohort has seen.

## State of the gate, plainly

Three shapes are now defended per-item (values, diagnostics, hunks). Locations are defended only in bulk. Until that is
per-location, a render can drop any number of locations as long as it keeps one.
