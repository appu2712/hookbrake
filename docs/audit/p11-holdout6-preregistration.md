# P11 fresh cohort 6 preregistration — the same standard, on four families no cohort has scored

Written and committed **before** any file in this cohort is scored. The generator that produces the files
(`tools/make_holdout_cohort6.py`) is committed with this document, and `--check` reproduces every file byte for byte.

Nothing from cohort 5 is reused except the standard itself: not a fixture, not a threshold, not a tie-break. Cohort 5's
verdict stands as recorded (failure on rule 1) and its files are untouched. Cohort 5 is a spent cohort and is not
re-run.

## Cohort (fixed now)

| File | Family | Characters | Lines | Why it is new |
| --- | --- | ---: | ---: | --- |
| `tests/fixtures/holdout6/pytest_tracebacks.txt` | pytest failures with assertion values and a traceback in captured stderr | 2,142 | 56 | no cohort has scored Python test output or a traceback |
| `tests/fixtures/holdout6/jest_failures.txt` | Jest failures with expected/received and a source diff | 1,134 | 43 | no cohort has scored JavaScript test output or a source diff |
| `tests/fixtures/holdout6/dotnet_build_errors.txt` | Roslyn/MSVC parenthesised diagnostics after 20 restore lines | 1,898 | 33 | no cohort has scored a parenthesised compiler location |
| `tests/fixtures/holdout6/cargo_test_failures.txt` | cargo test panics with `left`/`right` values after compile noise | 1,652 | 53 | cohort 4 scored cargo *build warnings*; test panics are a different shape and a different parser |

Each mixes a few decisive facts with a large volume of non-fact lines (PASS lines, restore lines, compile lines,
summaries), which is the shape the standard exists for: keep every fact, state what was left out.

## Loss versus noise, defined before the run

This is the definition the preservation rule uses, and it is fixed here so a later reading cannot move it.

**A loss** is any line in the original that carries something a reader must act on:

- a diagnostic with a location and a message: `path:line[:col]: message`, `path(line,col): message`;
- a failing test's identity and comparison: `FAILED path::test`, `E assert A == B`, `Expected: X` / `Received: Y`,
  `assertion \`left == right\` failed` with its values;
- a panic or exception site: `panicked at path:line:col`, a traceback frame `File "path", line N, in f`, the final
  `SomeError: message` line;
- a diff hunk header `@@ -a,b +c,d @@` and the changed lines under it.

**Noise** is everything else: progress and summary lines, `PASS`/`ok` lines, restore and compile lines, cached steps,
blank lines, separators, and notes that carry no location and no value.

A payload may drop noise freely. It may drop a loss only by stating how many facts it left out and naming the route
back to the original. One silent dropped loss fails the cohort.

## The condition (fixed now)

Primary: the settled standard, `declared-class-with-count` — every candidate keeps every fact, or states how many it
left out and where they are recoverable.

The comparator is the best single simple strategy among `native`, `compactor` and `diagnostics-events`, held to the same
standard by the same function (`controller.apply_safety_standard`). A strategy that does not apply, or that the standard
refuses, falls back to native.

## Endpoint and gate (frozen)

Endpoint: total model-visible characters emitted across the cohort, summed over files. Local characters; no provider
token count exists in this environment.

Gate, in order, all fixed before the run:

1. **Preservation, zero tolerance, by the definition above.** For every file, every loss in the original is present in
   the payload, or the payload states the omission with a count and a recovery route. One silent omission fails the
   whole cohort.
2. **No unsafe selection.** Nothing emitted that its own verifier rejects.
3. **Noninferior on the total** against the best single simple strategy at the same standard.
4. **Noninferior on every file**, not only on the total.
5. **Zero hidden model-visible overhead, no added call.**
6. **Run once.** A failure, a refusal or a decline-heavy outcome is reported as it comes. No re-run.

## Cap and arm assignment (fixed now)

- **Sessions: zero. Provider tokens: zero. Spend: zero.** This cohort is scored locally on the four files above.
- Bounded to those four files, one scoring run, no re-runs and no substitutions.
- Arms, in this order per file: `native` (the original, unchanged), `compactor` (the simple strategy), `diagnostics-events`
  (the structured render), then `controller` choosing among them under the standard. Arm assignment is fixed here so a
  later pass cannot reorder it.

**Kept distinguishable from the other queued spend.** The silence-on-clean pair is a separate item: two live sessions,
150,000-token ceiling each, about 80,000 tokens observed for a comparable pair, and it needs the user's authorisation.
Nothing in this cohort touches it, and a cohort result cannot be read as evidence for or against it.

## What would make this cohort refuse rather than decide

- If the best single simple strategy ties the controller on all four files, the cohort cannot distinguish them and the
  honest verdict is "cannot decide", not a pass.
- If the controller declines on most files, the outcome is decline-heavy and is reported as that.
- If any file shows a silent omission, the cohort fails on rule 1 whatever the characters say.
- If a family turns out not to exercise the shapes it was chosen for, that is reported as a cohort defect, not as a
  result about the strategy.

## Known limits, stated before the run

- Characters, not tokens.
- Per-file hindsight selection, so a noninferiority result is not evidence about a live policy.
- Four generated files are not a survey of these families; they are a cohort for one decision.
- Three of these four shapes were defended by the gate only as of today (traceback frames, parenthesised diagnostics,
  diffs). The cohort therefore tests the gate as much as the strategy, and a rule-1 failure would say more about the
  gate than about compaction.
