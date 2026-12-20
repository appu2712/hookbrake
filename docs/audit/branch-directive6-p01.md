# What is on `directive6/p01`, and where to read it

One review branch for this programme, by the supervisor's decision: a reviewer who wants a smaller diff is given a
range, not a second branch.

## Contents

Directive 6, phases P00 to P11, plus the corrections the supervisor returned on 15 December. In order: baseline
reconciliation, the correctness and accounting work, instruments, research, the IR and artifact store with bounded
retrieval and the independent verifier, multi-candidate compression, session identity and the semantic graph, the
repository index and targeted retrieval, the local query engine, and the P11 controller with its preregistered cohorts.

The branch is a continuation of the pinned baseline `bf55aa8c37cc9f637d27f5382a3ab8cdaaa6ba69`, which is also pushed as
`review/audit-phase-a-arm-wiring` for the arm-wiring work that precedes this one.

## Where the audit documents live

`docs/audit/`. The ones a reviewer should read first, in this order:

1. `item2-round3.md` - the recovery-pointer defect and its fix at the cause, the canonical FAILED form, and the wrap
   golden regenerated once with a before and after per row.
2. `p06-identity.md`, `p06-exposure.md` - what a session is, what a delivery records, and the selection queries.
3. `p07-repo.md` - bounded source queries over the existing index, with the freshness weakness stated where it bites.
4. `p08-local-compute.md` - the local query engine and exactly what a live host would have to measure.
5. `p11-holdout4-preregistration.md` and `p11-holdout4-result.md` - the settled safety standard, run once.
6. `p12-acceptance-matrix.md` and `p12-feature-matrix.md` - both generated from the parser and the test tree, so they
   cannot drift from the code without the generator changing.

## The state of P11, stated plainly

The cohort 4 result is **a failure of its own noninferiority rule, not a pass**: the controller emitted 12,411 local
characters against the best simple strategy's 12,301, so the primary condition is noninferior: False. The whole gap is
the omission statement the settled standard requires the controller to carry while the comparator in
`tools/p11_eval.py::_simple` is held only to the looser `declared-class`. That is a defect in the evaluation harness
against the preregistration's own "same standard" wording, recorded rather than fixed by re-running the spent cohort.

What did hold, with zero exceptions: preservation. Nothing was emitted that its own verifier rejected, and the one
payload carrying an omission carried its count and recovery route. The control condition under the stricter
`facts-preserved` standard was noninferior (14,813 against native 21,936) with two declines.

No gate is claimed on characters alone, no character figure here is a token figure, and no live host has measured
anything.
