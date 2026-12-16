# Extraction completeness: the independent gate, and where each of the ten items stands

Supervisor directive of 16 Dec, received after cohort 5's failure. Cohort 5 stays a recorded failure; nothing here
reinterprets it. This document is the audit he asked to see before cohort 6 is prepared, written as status rather than
as intent: what is landed, what is partial, what is still open, and what the gate cannot see.

## The posture

Exact native pass-through is now the default whenever completeness cannot be established. The mechanism is
`src/hookbrake/completeness.py`, and it is a precondition, not a document: `candidate.diagnostics_candidates()` calls
`completeness.assess(original, payload)` before it offers any render, and a verdict other than `complete` records a
rejection and offers nothing, so the native output stands.

Three outcomes, one of which permits an optimization:

| verdict | meaning | what happens |
| --- | --- | --- |
| `complete` | every diagnostic-shaped line in the raw text is carried in the payload, or a stated omission count covers what is not shown | the render may be offered |
| `incomplete` | the raw text carries diagnostic lines the payload does not account for | refused, native output stands |
| `unknown` | the gate recognises no diagnostic shape in text too long to be trivially safe | refused, native output stands |

The gate reads shapes from the original's own text, never from the parser's events. That is the whole point: the fact
check compares what the parser extracted with what the payload carries, so a line the parser never saw had nothing to
compare against and the payload passed. Cohort 5's 45 Go build diagnostics passed exactly that way.

Recognised shapes: `path:line[:col]: message`, `path(line,col): error TS1234:`, severity-prefixed compiler lines,
test-failure markers (`FAILED`, `--- FAIL:`, `FAIL`, jest bullets), rustc/error codes (`error[E0123]:`, `error:`),
Python traceback headers, and merge-conflict markers (`CONFLICT`, `<<<<<<<`, `fatal:`).

## Where each of the ten items stands

| # | item | status |
| --- | --- | --- |
| 1 | audit every diagnostic parser | **partial**: the registry is audited in code (`CONTRACTS` in `completeness.py`) for pytest, python-traceback, go, rustc, typescript, jest, gcc, clang, git, generic, hbdiag. `cargo` has no parser of its own; its output is read by rustc's shapes plus the generic fallback, which is a gap rather than a coverage claim. The audit rows still need writing out per parser with the class lists they claim. |
| 2 | explicit coverage contracts | **landed in code**: `CONTRACTS` maps each parser to the classes it claims. `completeness.audit()` compares a claim against what the gate can see and marks a claim the gate cannot check as `unverifiable`. |
| 3 | independent completeness gate | **landed**: `completeness.assess`, shape-based, parser-independent, wired as a precondition on the offering path. |
| 4 | unparsed or ambiguous output preserved or declined | **landed**: `incomplete` and `unknown` both decline. Ambiguity resolves to decline by construction, because a diagnostic-shaped line that is not accounted for is treated as missing. |
| 5 | verify identities, severity, locations, expected/actual, causes, multiplicity, counts, execution outcomes | **partial**: identities and locations are covered by the gate's accounting and by the coverage gate's expected/actual check; multiplicity and counts by the inventory's per-class counts; execution outcomes by the canonical `FAILED` form and the summary line. **Chained causes are not verified** (a traceback's `The above exception was the direct cause of...` chain is preserved as text, not checked as a chain), and severity is read only where the shape carries it. |
| 6 | mixed outputs, unsupported formats, incomplete logs, multiline errors, unseen structures | **open**: the mixed-class and unseen-structure fixture set does not exist yet. What exists is single-class evidence: the pytest fixtures, and the cohort 5 Go file. |
| 7 | mutation and adversarial tests for parser blind spots | **open**. |
| 8 | mandatory compile errors must never disappear because a recovery artifact exists | **partial**: the gate declines on content, not on the presence of a route back, and the cohort 5 Go file is a standing regression that the payload which shipped 45 errors short is now refused. A test that asserts the artifact's presence does not change the verdict is still owed. |
| 9 | do not relax preservation to gain compression | **policy recorded, and it binds P08**: the 08.3 efficiency analysis reports compression only under the preservation rule, and a candidate that shrinks a payload by removing the ability to get the original back is not smaller, it is less. |
| 10 | correct the weakness, run targeted regressions and the full suite, then a fresh preregistered holdout | **suite green this round** (1,867 passed, 2 skipped, 5,357 subtests, reconciled against `--collect-only` = 1,869). Items 6 and 7 are open, so this item is not complete and cohort 6 is not prepared. |

## Two test decisions, recorded rather than quietly loosened

**The Go file carries 47 diagnostic-shaped lines, not 45.** The cohort 5 fixture's 45 build diagnostics are joined by
two `window_test.go:42: got 41, want 42` test-failure detail lines, which match `path:line: message` and are equally
real diagnostics. The gate counts 47. The assertion now states 47 and separately asserts that 45 of them are the build
diagnostics (`unused variable`), so the number the cohort cares about stays explicit rather than becoming a round
figure. No disambiguation rule was invented to force 45: suppressing two genuine diagnostics to make a count match a
headline would be the defect this gate exists to catch.

**A stated omission count covers every unaccounted diagnostic, not just the ones whose text matches.** The payload's
own statement ("N diagnostic facts left out of this view") was being checked against a `missing` list that only held
lines whose identity text differed from the payload's form, so a correct statement was scored `incomplete`. The fix is
in the accounting: the stated count is compared with the total number of unaccounted diagnostic lines. The assertion
was not loosened; the arithmetic was wrong.

## What the gate cannot see, stated plainly

The gate is shape-based, so a diagnostic class with no shape in its table is invisible to it. It mitigates that in one
direction only: text long enough to hide a diagnostic, in which it recognises no shape at all, is `unknown` and
declines. If a payload contains one recognised shape and one foreign class the table does not know, the gate will call
the payload `complete` while the foreign class goes unaccounted. That is the gate's blind spot, it is the same class of
blind spot as the one that produced cohort 5 (smaller, not absent), and item 7's adversarial work is where it gets
attacked.

## Not claimed

- No live host has measured anything in this round. Every figure above is a local count.
- Cohort 4 and cohort 5 remain failures. The gate is a fix forward, not a re-score.
- Cohort 6 is not scheduled, not prepared, and nothing from cohorts 4 or 5 will become a fixture for its threshold.
