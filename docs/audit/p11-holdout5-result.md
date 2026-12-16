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

## The class fix, and the regression fixture

Two changes, committed together, both aimed at the class rather than the instance.

**The coverage gate now defends build diagnostics as a category.** A line of the form `path:line[:col]: message` is a
fact in the same sense a test failure is: it carries a location and a message, and a render that drops it has lost an
error. The gate reads those lines **from the original's own text**, never from a parser's view of it, which is the
whole point - the failure it defends against is a parser that never saw the line. A render passes if it carries the
lines, or names their locations, or states how many facts it left out. Otherwise it is refused with a count.

It is not a Go case. The same rule covers `src/engine.rs:212:19: error[E0308]: mismatched types`,
`src/Main.java:248:7: error: cannot find symbol` and `internal/window/window.go:12:2: unused variable budget`, all
tested without any parser for those languages.

**The regression fixture is cohort 5's own Go file.** `test_the_gate_refuses_the_cohort5_payload_that_shipped_45_errors_short`
feeds the exact payload that shipped to the gate and requires a refusal naming build diagnostics. Cohort 5 stays a spent
cohort for results; it is now also permanent evidence for the gate.

**The encoding defect is closed too.** `repotools.decode_exactly` never substitutes a character: BOMs are honoured
(UTF-8, UTF-16 LE/BE), then UTF-8 strict, then Latin-1 - which cannot fail and maps every byte to a code point, so the
text is a faithful reading of the bytes and the encoding is reported in the provenance. A file that cannot be decoded
exactly is refused with `certainty="undecodable"` and is not searched at all, rather than searched with U+FFFD standing
in for the source. Four tests, including one that asserts no returned line contains a replacement character.

## Follow-up: the parser was the blind half, and it is fixed

The gate refused the payload that shipped 45 build diagnostics short, and the parser that produced it was the reason
the diagnostics were never seen: `go build` prints `path:line:col: message` with no severity word, and the Go parser
claimed the output on its test lines while ignoring the build lines. It now extracts them, plus the package-level
execution outcome.

Cohort 5 remains a failure and its verdict is unchanged. What changed is that the same file now reads complete to the
gate and its render is larger than the original, so the decline is a size decision rather than an ignorance one; and a
verbose Go log with build errors compresses again. See `item3-completeness-gate.md` for the numbers.
