# P11 result: unified controller, shadow mode — gate UNCLAIMED

Preregistration: `docs/audit/p11-preregistration.md`, committed as `5030788` before any controller outcome was computed,
sha256 `15dfc93f8204d00be82877edde6cd0feb3b0f3cfdd56b93b2e28bae2674133ac`. This document reports what happened, including
where the run did not follow the plan.

**Status: shadow mode reached; gate unclaimed.** The preregistered holdout run failed. The cause is identified, the code
now matches the preregistration, and the holdout is spent, so the corrected result cannot be claimed as the gate. That
is the whole of it; the sections below are the detail.

## What was built

`src/hookbrake/controller.py` — a selector, not a transformation. Hard constraints from P11 11.1 are checked first, with
unknown kept distinct from pass. Each candidate is built by an existing mechanism and verified independently against
the original before it can be chosen. Declining is a first-class outcome with a recorded reason. Shadow mode is the only
mode: `emitted` is always the baseline payload, `overhead_chars` is always 0, and the module has no code path to a tool,
subprocess, network endpoint or model. The kill switch is the config key `controller_enabled`, default false.

`tools/p11_eval.py` — the evaluation the preregistration governs. `tests/test_p11_controller.py` — 14 tests, including
the dev-split evaluation and the two-standards comparison. The holdout is deliberately not run by the suite.

## The runs

Local characters of the payload the model would see. Not provider tokens.

### Dev split, preregistered standard (declared-class) — PASS

| Fixture | native | compactor | diagnostics-events | controller chose |
| --- | --- | --- | --- | --- |
| noisy_pytest_1fail59pass | 5,869 | 1,230 | **345** | diagnostics-events, 345 |
| noisy_pytest_40fail | 20,074 | 15,326 | **2,785** | diagnostics-events, 2,785 |
| long_traceback | 17,481 | **3,912** | 157 (unverified) | compactor, 3,912 |

Totals: native 43,424; compactor 20,468; diagnostics-events 20,611 (unsafe on 1 fixture); **controller 7,042**.
Best single simple strategy: compactor, 20,468. Noninferior on the total and on every fixture. Zero unsafe selections,
zero overhead characters, emitted byte-identical to native everywhere, 0 declines.

### Holdout split, preregistered run — FAIL

| Fixture | native | compactor | diagnostics-events | controller chose |
| --- | --- | --- | --- | --- |
| build_gcc_errors | 31,368 | **4,297** | 23,716 | diagnostics-events, 23,716 |
| build_gcc_interleaved_canary | 31,420 | **4,297** | 23,716 | diagnostics-events, 23,716 |

Controller 47,432 against the compactor's 8,594. Worse on both fixtures, by 5.5x in total. Gate clause 7 failed, so the
gate is not met.

### Why it failed, and what the fix was

The controller rejected the compactor's build-log candidate at a post-gate of my own making: `complete_render_verified`
was marked *fail* whenever the fact-level invariant showed dropped facts, even though that candidate's safety claim is
the recovery route (an artifact that was read back and matched), not fact-level completeness. That made the
declared-class standard behave as the stricter one without saying so, and it is not what the preregistration fixed
("no selection fails the independent verifier for its preservation class").

The post-gate now reports `complete_render_verified` as not-applicable for an artifact-route candidate, with that reason
stated, and the fact-level result stays visible in the candidate row. A test pins both standards on the build-log
fixture so this cannot drift again.

### Post-hoc, on a spent holdout — reported, not claimed

With the corrected post-gate: controller 8,594, tying the compactor on both fixtures, noninferior on total and per
fixture, zero unsafe, zero overhead. **This is not the gate.** The holdout was run once, it failed, and re-running after
a code change is exactly the tuning-on-confirmatory-data the preregistration forbids. A fresh cohort is needed, and it
must be preregistered before it is run.

### The two safety standards, and what they cost

| Standard | Dev controller | Dev best simple | Holdout controller | Holdout best simple |
| --- | --- | --- | --- | --- |
| declared-class (preregistered) | 7,042 | 20,468 (compactor) | 8,594 | 8,594 (compactor) |
| facts-preserved (stricter) | 7,042 | 20,611 (diagnostics-events) | 47,432 | 47,432 (diagnostics-events) |

At the stricter standard the compactor is unsafe on both build fixtures: it drops 139 diagnostic facts (warnings) per
log. Recovering them costs 5.5x the characters. That trade is the user's to make, and it is the single most
load-bearing thing in this phase: "never chooses an unsafe candidate" and "noninferior on characters" pull in opposite
directions exactly here.

## Findings worth keeping

1. **No single simple strategy is safe across this corpus.** The diagnostics event renderer drops a `RuntimeError` fact
   on `long_traceback` (157 characters, unverified) and the compactor drops 139 warnings on the build logs at the
   fact level. The selector's contribution on this corpus is avoiding those emissions, not saving characters.
2. **The character endpoint cannot show what the controller is for.** The controller picks per fixture with full local
   information, which is hindsight a live policy would not have. Its 7,042 against 20,468 on dev is per-fixture
   selection, not a policy that could run live. The endpoint that matters is cost per solve from real sessions, which
   needs the live harness — P13 territory.
3. **Zero declines on this corpus.** Every fixture had a verified candidate above the gain floor, so the decline path
   was never taken here. It is exercised by tests instead: no candidate, unknown caller fact, internal fault, config
   off, marginal saving. Main expected frequent declines; on these five fixtures the honest count is zero, and the
   reason is that the corpus is all large failing-output logs, which is where compaction applies.
4. **The interpretation of one 11.1 constraint decided the gate.** `complete_render_verified` for an artifact-route
   candidate is either "not claimed" or "failed"; both readings are defensible and they differ by 5.5x on the holdout.

## Gate, clause by clause

| Clause | State | Evidence |
| --- | --- | --- |
| Beats or is noninferior on the preregistered dev evaluation | met | 7,042 vs 20,468, and noninferior per fixture |
| Holds out independently | **not met** | preregistered holdout failed; post-hoc ties on a spent holdout |
| Never chooses an unsafe candidate | met | 0 unsafe selections in dev and holdout; unverified candidates recorded and rejected |
| Zero hidden model-visible overhead | met | `emitted` byte-identical to native on all 5 fixtures; overhead 0; no added call path (source check) |
| Tested fallback | met | six paths: no candidate, unknown caller fact, verifier failure, internal exception, marginal saving, config off |
| No automatic promotion | honoured | off by default; shadow only; nothing wired to an emission path |

## What would settle it

- A fresh holdout cohort, preregistered, in a family that is neither pytest nor gcc output (JSON tool payloads and
  table output are the obvious gaps), run once after the post-gate correction.
- The live harness for a cost-per-solve endpoint, which is what the directive actually asks about; without it, no
  claim here should be read as being about provider cost.
- A user decision on the safety standard, because it is the difference between 8,594 and 47,432 characters on build
  logs and between 139 warnings kept or only recoverable from an artifact.

## Addendum, 15 Dec 2026: a third standard and a fresh cohort, both prepared rather than run

Main's decision: the standards question is a product-contract decision, and while it is open nothing is re-run.

**Third standard, candidate only.** `declared-class-with-count` sits between the two existing standards. It admits an
artifact-route candidate that left facts out, and requires the payload to state how many and that they are recoverable.
On the first cohort's build log that is 4,408 characters against 4,297 silent or 23,716 fact-preserving:

```
[hookbrake: 139 diagnostic facts left out of this view; all recoverable from the stored original named above]
```

It is not the default (`declared-class` still is), it touches no emission path, and the controller remains off and
shadow-only. If the count cannot be read from the invariant's own report, the standard declines with
`cannot_state_the_omission_count` rather than stating a guess.

**Fresh cohort, prepared and preregistered, not run.** `docs/audit/p11-holdout2-preregistration.md` fixes four files in
the two families the first preregistration named as the gap: two JSON tool payloads (102,716 and 18,695 characters) and
two aligned tables (38,972 and 38,492). They are generated by `tools/make_holdout_cohort.py` from fixed seeds, and the
suite checks that they regenerate byte for byte. The candidate set is unchanged on purpose: adding a strategy for this
cohort would change the object under test between the two evaluations. A test asserts the evaluation script does not
reference the cohort at all, so it cannot be run by accident.

The preregistration carries one open parameter, the settled safety standard, to be filled by one dated amendment line
before the run. The run happens once, after Main confirms the standard.
