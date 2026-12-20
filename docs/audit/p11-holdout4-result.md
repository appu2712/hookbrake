# Cohort 4 result: the settled standard, on build and linter logs

Preregistered in `docs/audit/p11-holdout4-preregistration.md` at commit `0cd59da`, before any file in the cohort was
run. Run once per condition, as preregistered. Local characters; no provider token count exists here.

**Headline, reported as it came: the primary condition fails its own noninferiority rule, by 110 characters on one
file, and the reason is a defect in the comparator rather than in the controller.** Both are set out below, and cohort 4
is spent - it is not re-run.

## Primary condition: the settled standard (`declared-class-with-count`)

| File | native | compactor | controller | choice |
| --- | --- | --- | --- | --- |
| cargo_build_warnings.txt | 4,802 | 2,290 | 2,400 | compactor |
| maven_build_warnings.txt | 8,475 | 3,894 | 3,894 | compactor |
| eslint_errors_warnings.txt | 6,091 | 3,549 | 3,549 | compactor |
| ci_parallel_jobs.txt | 2,568 | n/a | 2,568 | decline |

Totals: controller **12,411**, best single simple strategy (compactor) **12,301**, native 21,936.
**Noninferior: False.** One decline, zero unsafe selections, zero hidden overhead, emitted byte-identical to native
everywhere (shadow mode).

Preregistered rule 1 (every error line survives, or the payload states the omission with a count and a verified recovery
route): **holds, zero exceptions.** Nothing was emitted that its own verifier rejected, and the only payload carrying an
omission carries its statement.

### Why it lost, exactly

The whole 110-character gap is the cargo file: the controller emitted 2,400 where the plain compactor emitted 2,290, and
the difference is the stated omission - the count and the recovery route the chosen standard requires. The controller
paid for stating what it left out; the comparator did not.

That is a **defect in the evaluation harness, not a finding about the controller**: `tools/p11_eval.py::_simple` applies
the standard only for `facts-preserved`, so at `declared-class-with-count` the comparator is held to the looser
`declared-class` and keeps the 110 characters the controller must spend. The preregistration says the comparator is
evaluated "at the same standard", so the comparator was implemented against a different rule than the one written down.

What that means for the numbers: the honest reading is that the two arms are within the size of the omission statement
of each other on this cohort, and the preregistered rule was applied to an unfair comparator. It does **not** mean the
controller would have passed - it means this cohort cannot decide the question, and saying "it would have passed if we
fixed the harness" is exactly the after-the-fact reasoning the preregistration forbids. The fix belongs in a new
preregistered cohort.

## Control condition: the stricter standard (`facts-preserved`)

| File | native | compactor | controller | choice |
| --- | --- | --- | --- | --- |
| cargo_build_warnings.txt | 4,802 | 4,802 (unverified, fell back) | 4,802 | native |
| maven_build_warnings.txt | 8,475 | 8,475 (unverified, fell back) | 3,894 | compactor |
| eslint_errors_warnings.txt | 6,091 | 6,091 (unverified, fell back) | 3,549 | compactor |
| ci_parallel_jobs.txt | 2,568 | 2,568 (unverified, fell back) | 2,568 | decline |

Totals: controller **14,813** against native **21,936**. **Noninferior: True.** Two declines, zero unsafe selections.

The instructive part is the comparator: under the stricter standard the plain compactor's output fails its own
verification on three of four files and falls back to native, while the controller still finds a verified candidate on
two of them. That is the standard doing real work - and it is also the 5.5x price the user declined to pay, visible here
as 14,813 against 12,411 for the same four files.

## What this cohort establishes, and what it does not

Establishes: on build and linter logs, under the settled standard, every emission was verified and every omission was
stated; the choice cost 110 characters on one file where the omission statement was required; and the stricter standard
costs 2,402 more characters across the same four files while breaking the plain compactor's own verification on three.

Does not establish: that the controller is noninferior to the best simple strategy at the settled standard, because the
comparator in this harness was not held to that standard. That question needs a new cohort with the comparator fixed
first, preregistered before it runs.

## Numbers

All figures are local characters of the payload the model would see. No provider token count exists in this
environment, no live host has measured anything, and nothing here is a saving claim.

    split: cohort4   primary standard: declared-class-with-count
    controller 12411   compactor 12301   native 21936   noninferior: False (110 chars, one file)
    declines 1   unsafe 0   overhead 0   emitted == native: True

    split: cohort4   control standard: facts-preserved
    controller 14813   native 21936   noninferior: True
    declines 2   unsafe 0   overhead 0   emitted == native: True
