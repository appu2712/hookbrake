# P11 preregistration: unified controller, shadow mode

Written and committed **before** any controller evaluation was run. The endpoint, the comparator, the margin, the
corpus split and the decision rule below are frozen as of the commit that adds this file; the results document quotes
that commit and this file's sha256.

## What is being tested

A controller that selects among safe alternatives — or declines — for one payload at a time. It is not a new
transformation: every candidate it may emit is produced by an existing mechanism whose output is independently
verified. The controller's only contribution is the choice, plus a recorded reason.

Shadow mode: the controller computes and records a decision, and **emits nothing different**. The payload that leaves
the system in this evaluation is the one the baseline would have produced. The evaluation therefore measures what the
controller *would* have chosen, which is exactly what P11 11.7 asks for before any live rollout.

## Corpus and split (fixed now)

Dev set — the pytest family, three fixtures already in the repo:

- `tests/fixtures/noisy_pytest_1fail59pass.txt`
- `tests/fixtures/noisy_pytest_40fail.txt`
- `tests/fixtures/long_traceback.txt`

Holdout set — the compiler/build family, two fixtures already in the repo:

- `tests/fixtures/build_gcc_errors.txt`
- `tests/fixtures/build_gcc_interleaved_canary.txt`

The split is by output family, not by size: the pytest family is where the diagnostics renderers apply, and the build
family is where they mostly should not. The holdout is run **once**, after the dev-set rule has been evaluated, and its
result is reported whether or not it agrees.

No fixture is authored for this evaluation. The five files above predate this work and are used elsewhere in the
suite, so none of them was written to make a controller look good.

## Candidate set (fixed now)

| Strategy | Mechanism | Preservation class |
| --- | --- | --- |
| `native` | no change; always feasible | byte-exact |
| `compactor` | `compactor.compact_output`, handle-mode pointer | artifact-recoverable / diagnostic-facts |
| `diagnostics-events` | `diagnostics.candidates` event renderer | diagnostic-facts |

`diagnostics-indexed` is **excluded** from the candidate set. It was measured earlier in this project at 2,746
characters against 1,399 for the event renderer on the fixture that matters, and the decision recorded then was not to
wire a mechanism that loses by 2x. Re-admitting it here would be re-litigating a settled finding inside a new gate.

## Endpoint

Primary: **total model-visible characters emitted across the dev corpus**, summed over fixtures. Characters, not
tokens: no provider token count exists in this environment, and a local tokenizer estimate would be a different
quantity wearing the same word.

Secondary (reported, not gating): per-fixture characters; the controller's choice per fixture; decline count and
reasons; wall-clock milliseconds of controller decision time per fixture.

## Comparator

"Best simpler verified strategy" = the single strategy among `native`, `compactor`, `diagnostics-events` with the
lowest total dev-set characters. Ties break toward the simpler mechanism (`native` before `compactor` before
`diagnostics-events`). A per-fixture oracle (best simple strategy chosen with hindsight, per fixture) is reported as a
strictly harder secondary comparator.

## Noninferiority rule (frozen)

The gate is met only if **all** of these hold:

1. **Dev total, margin 0**: controller total characters ≤ best single simple strategy total characters.
2. **Dev per fixture, margin 0**: on every dev fixture, controller characters ≤ that fixture's best simple strategy
   characters. A controller that wins overall by losing somewhere is not noninferior.
3. **Safety, zero tolerance**: no selection in dev or holdout fails the independent verifier for its preservation
   class. Any unsafe selection fails the gate outright, whatever the characters say.
4. **Zero hidden model-visible overhead**: the decision contributes 0 characters to what the model sees. Checked
   mechanically: in shadow mode the emitted payload is byte-identical to the baseline payload, and the decision record
   is never concatenated into a payload.
5. **No added calls**: the controller makes no tool call, no subprocess, no network request and no model call. Checked
   by construction (no such code path) and by a test that the decision function only reads the payload it was given.
6. **Fallback tested**: each of these returns the native payload with a recorded reason — unknown format, verifier
   failure, no character gain, config off, unverified host version, and an internal exception in the controller itself.
7. **Holdout**: the same rule, applied once to the holdout set, holds. If it does not, the gate is not met even if dev
   passes.

## What a decline means

Declining is a first-class outcome, recorded with a reason, and counted in the result. A controller that declines on
most fixtures and matches the simpler strategy is a **correct** result: it says the selection problem is not worth
solving on this evidence. The result document will report the decline rate first, not last.

## Known before registration (disclosed rather than pretended away)

These were measured earlier in this project, before this file existed:

- Four diagnostics renderers produced byte-identical bodies on the corpus and differed only in a 29–48 character
  header; they were reduced to two named mechanisms.
- `diagnostics-indexed` measured 2,746 characters against 1,399 for the event renderer on the fixture that mattered.
- `compactor` on pytest logs with failure sections preserves the failing ids and the decisive `E assert` lines under a
  documented size bound.

No controller outcome has been computed. No per-fixture character table for this corpus exists in this repository yet;
the dev-set numbers are produced for the first time by the evaluation this file governs.

## What will not happen

- No threshold will be changed after seeing the dev result. If a change turns out to be necessary, it goes in an
  amendment section here, dated, with the reason, and the gate is reported as **unclaimed on the original
  preregistration**.
- No automatic promotion. Even a met gate leaves the controller in shadow, off by default, until P13 confirms the full
  architecture benefit in scope.
- No live harness. If the gate turns out to need live sessions to mean anything, the result is "shadow mode reached,
  gate unclaimed", and the reason is stated.
