# Cohort 6 result: rule 1 fails again, and it is the gate

Preregistered in `docs/audit/p11-holdout6-preregistration.md` at commit `adce599`, before any file was scored. Run
once, 18 December 2026, on the four files the preregistration fixed. Local characters only; no provider tokens, no
sessions, no spend.

**Verdict: FAILURE of rule 1 (preservation, zero tolerance) on three of four files. The strategy did not fail; the
verifier did.** The controller chose the `diagnostics-events` payload on three files and each of those payloads drops
facts the frozen definition counts as losses, while the verifier marked every one of them verified.

## Rules 2 to 6: pass

| Rule | Result |
| --- | --- |
| 2. No unsafe selection | 0 unsafe emissions |
| 3. Noninferior on the total | controller 3,185 vs best simple 3,185: noninferior |
| 4. Noninferior on every file | true |
| 5. Zero hidden overhead, no added call | overhead 0 characters |
| 6. Run once | this run; no re-run |

Totals by arm: native 6,826, compactor 6,826 (it declined all four files), diagnostics-events 3,185. One decline
(`dotnet_build_errors.txt`, where the controller kept native).

## Rule 1: what was dropped, file by file

| File | Loss lines in original | Dropped silently | Payload chars |
| --- | ---: | ---: | ---: |
| `pytest_tracebacks.txt` | 7 | **3** | 678 of 2,142 |
| `jest_failures.txt` | 4 | **4** | 355 of 1,134 |
| `dotnet_build_errors.txt` | 5 | 0 (declined, native stands) | 1,898 |
| `cargo_test_failures.txt` | 4 | **4** | 254 of 1,652 |

The lines that went missing, verbatim from the originals:

- pytest: `File "/work/svc/app/calc.py", line 12, in divide`; `FAILED tests/test_window.py::test_parse_window - assert
  41 == 42`; `FAILED tests/test_calc.py::test_divide_zero - ValueError: bad input`.
- Jest: `Expected: 42`; `Received: 41`; `Expected substring: "width must be positive"`; `Received message:   "width must
  be even"`.
- cargo: `thread 'window::tests::rounds_up' panicked at src/window.rs:42:5:`; `left: 41`; `right: 42`; `thread
  'budget::tests::rejects_zero' panicked at src/budget.rs:12:5:`.

Every one of those is a fact a reader must act on by the preregistration's own definition, and none of the payloads
states an omission.

## Why this is the gate and not the strategy

The controller does not invent payloads; it chooses among candidates and trusts a verifier. In this run each chosen
payload came back from `invariants.verify("diagnostic-facts", ...)` as verified, and `apply_safety_standard` therefore
accepted it. The strategy behaved correctly given what it was told; what it was told was wrong.

The same class of failure as cohort 5, one layer along. Cohort 5's gate could not see a Go build diagnostic because the
extractor never extracted one. Here the verifier cannot see a Jest `Expected:`/`Received:` pair, a cargo `panicked at`
site with its `left`/`right` values, a traceback frame inside captured stderr, or a `FAILED path::test` identity. Those
are the shapes this cohort was chosen to exercise, and the preregistration said in advance that a rule-1 failure would
say more about the gate than about compaction.

The split that matters for the fix: `src/hookbrake/coverage.py` was extended today to defend traceback frames,
parenthesised diagnostics, diff hunks and silently dropped assertion values, and the candidate path uses it. The
evaluation path used here verifies through `invariants.verify("diagnostic-facts", ...)` instead. Two verifiers, one
strengthened and one not, is exactly the arrangement that lets a payload be verified and lossy at the same time.

## What this does not establish

- Nothing about savings. Four synthetic fixtures are not real work, and characters are not tokens.
- Nothing about the controller's judgement beyond this: it chose the largest reduction available, which is what it is
  for, and the safety layer it relies on did not hold.
- Nothing about the other three families' parsers in general. One generated file per family is one sample.

## What must change before cohort 7

1. One verifier, not two: the evaluation path must verify through the same preservation check the candidate path uses,
   or the two must be merged with the loss definition from the preregistration as the single source.
2. The shapes this cohort found missing must be added to that verifier with tests: Jest `Expected`/`Received`, cargo
   panic sites with `left`/`right`, traceback frames inside captured output, and `FAILED path::test` identities.
3. Cohort 6 is spent. It is not re-run, and its verdict stands as recorded.
