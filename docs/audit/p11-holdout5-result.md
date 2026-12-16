# Cohort 5 result: a failure, on the first rule, and it invalidates the character figure

Preregistered in `docs/audit/p11-holdout5-preregistration.md` at commit `ea4b8f1`, before any file was scored. The
comparator fix it depends on landed at `daa44c9`, before these files existed. Run once. Local characters only; no
provider token count exists in this environment.

**Verdict: FAILURE of rule 1 (preservation, zero tolerance) on `go_test_failures.txt`. The noninferiority pass on
characters is void for that file, because the 417-character payload is smaller by dropping 45 Go compile errors.**

## The numbers, as they came

| File | native | compactor | controller | choice |
| --- | --- | --- | --- | --- |
| go_test_failures.txt | 3,222 | n/a | **417** | diagnostics-events |
| tsc_errors.txt | 6,591 | 4,230 | 4,230 | compactor |
| docker_build_error.txt | 3,828 | n/a | 3,828 | decline |
| mypy_notes_errors.txt | 5,825 | 4,336 | 4,336 | compactor |

Totals: controller **12,811**, best single simple strategy (compactor) **15,616**, native 19,466.
Noninferior on the total: **True**. Noninferior per file: **True on all four**. One decline, zero unsafe selections,
zero hidden overhead, emitted byte-identical to native in shadow mode.

Rules 2, 3, 4 and 5 pass. **Rule 1 fails.**

## Rule 1, file by file, with the evidence

| File | Error lines in the original | Present in the payload | Omission stated? | Rule 1 |
| --- | --- | --- | --- | --- |
| `tsc_errors.txt` | 45 | 42 verbatim, the rest named by the payload's own footer with the recovery handle | yes (footer names the handle and how to list them) | holds |
| `mypy_notes_errors.txt` | 38 | 33 verbatim | yes - `[hookbrake: 5 diagnostic facts left out of this view; all recoverable from the stored original named above]` | holds |
| `docker_build_error.txt` | 3 | 3 (the controller declined and the original stands) | not applicable | holds |
| `go_test_failures.txt` | **45 compile errors plus 2 failing tests** | **2 failing tests only** | **no** | **FAILS** |

The `go_test` payload in full:

    [hookbrake diagnostics] 2 events (2 fail)
    [hbdiag] fail go-test id=TestWindow e=- a=- at=window_test.go:42 | got 41, want 42
    [hbdiag] fail go-test id=TestBudget e=- a=- at=budget_test.go:12 | budget 3 exceeded: got 4

    FAILED (canonical form, for grep):
    FAILED TestWindow
    FAILED TestBudget

    failure locations (verbatim, from the original):
    window_test.go:42: got 41, want 42
    budget_test.go:12: budget 3 exceeded: got 4

Every one of the 45 `./pkgNN/util.go:N:2: unused variable xN` lines is gone, and nothing in the payload says so. Those
are not warnings: Go refuses to build with an unused variable, so they are compile errors, and the payload that "won"
won by deleting them.

## Why it happened, and it is not the controller's fault

The Go parser extracted two events (the two failing tests) and no events for the compiler errors. The fact check
compares what the parser extracted with what the payload carries, so with nothing extracted for those 45 lines there was
nothing to lose, and the payload passed verification. This is the same class of defect the coverage gate was built for in
P01/P05 - "the parser extracted nothing, so the fact check passed a render that dropped real content" - except the
coverage gate reads the original's own text for expected/actual values and locations, and a Go compile error line is
neither: it is `path:line:col: message` with no `E ` prefix and no assertion pair, so the gate has nothing to defend
either.

The parser family for Go build output is the gap. `go test` failure lines are recognised; `go build` diagnostics are not.

## What this means for the verdict, stated without softening

- The preregistered rule 1 fails, so cohort 5 is a **failure**, not a pass with a footnote.
- The noninferiority result is real but uninteresting: the controller ties the best simple strategy on all four files,
  so even without the rule-1 failure this cohort could not have shown the controller adds anything - it shows a safe
  selector, not a better one.
- The 417-character figure must not be quoted anywhere as a saving. It is 87% smaller because it is 45 errors smaller.

## What would have to change before another cohort is worth running

1. **Extract Go build diagnostics** (`path:line:col: message`) as events, so the fact check has something to defend.
2. **Extend the coverage gate** to defend the language-neutral error-line form - a `path:line:col: message` line whose
   message is not carried - so a parser gap cannot pass silently again. The gate exists precisely to catch "the
   extractor had nothing to compare"; this is a second shape it does not yet read.
3. Then a **new** cohort in the same families, preregistered before it runs. Cohort 5 is spent and is not re-run.

## Numbers

    split: cohort5   standard: declared-class-with-count
    controller 12811   compactor 15616   native 19466   noninferior: True   per-file: True
    declines 1   unsafe 0   overhead 0   emitted == native: True
    rule 1 (preservation, zero tolerance): FAILS on holdout5/go_test_failures.txt - 45 compile errors dropped silently

Local characters of the payload the model would see. No provider tokens, no live host, no saving claim.
