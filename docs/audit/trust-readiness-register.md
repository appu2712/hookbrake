# Trust-readiness register

One row per finding of the independent trust-readiness audit (December 2026). The audit is the
authority on what was found; this file is the authority on what has been done about it, at which
commit, and what is still open. It is written to be read by someone deciding what to trust, so it
keeps the negative evidence as well as the fixes.

**Status vocabulary is fixed by the audit.** A finding is only `fixed and verified` when a test in
this repository fails without the change and passes with it. Code existing is not a status.

## Where this stands

| ID | P | Finding | Status |
| --- | --- | --- | --- |
| HB-01 | P0 | Live host enforcement not established | **partially verified** - offline half fixed and verified; live half fixed and verified as a contract (`8e43b2f`), **blocked by unavailable host** to exercise |
| HB-02 | P0 | Malformed or unexpected hook input fails open | **fixed and verified** (unreadable, unmapped and oversized payloads) |
| HB-03 | P0 | Firewall coverage and threat model | **deferred with rationale** - see below |
| HB-04 | P0 | Secret protection is incomplete and host-dependent | **deferred with rationale** |
| HB-05 | P0 | Wrapper semantic fidelity and bypass routes | **deferred with rationale** |
| HB-06 | P1 | Retry breaker can mistake legitimate work for a stall | **partially verified** - the block now states what it observed; the measurement half is open |
| HB-07 | P1 | Lossy compaction can hide decisive evidence | deferred with rationale - not reached in this pass |
| HB-09 | P1 | Accounting and token estimator limitations | deferred with rationale - not reached in this pass |
| HB-10 | P1 | Local artifact retention and privacy | deferred with rationale - not reached in this pass |
| HB-12 | P1 | Config-write and policy integrity | deferred with rationale - not reached in this pass |
| HB-15 | P1 | Cross-platform installation and upgrade reliability | deferred with rationale - not reached in this pass |
| HB-16 | P1 | Operational overhead and concurrency | deferred with rationale - not reached in this pass |
| HB-17 | P1 | Documentation contradictions and stale claims | **partially verified** - the 0.5.3 status line now names 0.5.10 and says what was probed when; the rest of the pass is open |
| HB-18 | P1 | Independent adoption and release evidence | deferred with rationale - not reached in this pass |

Nothing in this register claims a host enforces a decision. No host command line was available in
the environment where this work was done, so no live enforcement was exercised.

## HB-01 - Live host enforcement not established

`partially verified`, commit `3174d74`.

The audit's core objection: a stored proof said `guarded` for a host name indefinitely, so a proof
made against one build, or against a hook command that has since been edited, kept being reported
as guarding the build actually installed.

Fixed: `hookbrake/hostcheck.py` fingerprints the environment a proof was made in - the HookBrake
version, a hash of the installed hook command, and the pair - and stores it with the proof.
`hookbrake selfcheck` now has a fourth verdict, `STALE PROOF`, for a proof whose environment no
longer matches, with the reason printed (`version changed: 0.5.9 -> 0.5.10`, `hook command
changed`). A stale proof is never rendered as guarded.

Verified: `tests/test_trust_readiness.py::StaleProofTests` - a fresh proof is not stale; a proof
from another build is stale and says which; a changed hook command is stale; the report prints
`STALE PROOF`.

### P0 follow-up: the live proof could be satisfied without this run's evidence

`fixed and verified`, commit `8e43b2f`.

Reproduction, as read from the source before the fix: `live_check` set `proven` when the host's output contained
the text `HookBrake:` **or** when any stored `probe_denials` entry mentioned the probe marker, provided the
throwaway remote had not moved. A host that printed that string without running anything, or a denial left over
from an earlier probe, therefore produced a guarded verdict with no working enforcement in this run.

Before: `proven` from `refusal or recorded`. After: a guarded verdict requires all three of
(a) the host's own output from this run carrying the exact probe command, which now includes a per-run nonce in
the throwaway branch name (`hookbrake-selfcheck-<nonce>`), so a host must have attempted this probe;
(b) HookBrake's own refusal record carrying that same nonce, so HookBrake is what stopped it;
(c) an unchanged throwaway remote, so nothing got through.
An earlier run's denial cannot satisfy (b) because the nonce differs, and text mentioning HookBrake satisfies
nothing on its own. Each missing piece is named in the evidence, and the verdict is `inconclusive` - never
guarded.

Tests: `tests/test_hostcheck.py` - `test_evidence_from_this_run_is_guarded`,
`test_a_host_that_only_echoes_the_refusal_is_not_guarded`,
`test_a_stale_recorded_denial_is_not_evidence_for_this_run`,
`test_a_host_that_never_attempts_the_probe_proves_nothing`, `test_a_host_that_runs_the_command_is_not_blocked`.
The two tests that previously asserted the weak contract were rewritten, not deleted.

The offline path was checked for the same mistake: `offline_check` runs the installed hook against a probe
payload and reads the deny out of that run's own output and exit status. It uses no recorded state, so it cannot
be satisfied by a stored proof.

**Blocked by unavailable host:** the other half of the finding is whether a host actually denies a
call when HookBrake tells it to. That needs a real host session. A user closes it by running, in a
real session of each host they use:

```
hookbrake selfcheck --live --host claude     # or codex, cursor, gemini, ...
```

and reading the verdict. Until that is run on a given host, `hookbrake selfcheck` says `NOT PROVEN`
for it. No claim in the README or the docs should say otherwise.

## HB-02 - Malformed or unexpected hook input fails open

`fixed and verified`, commit `1d9b512`.

The audit's objection: input the guard cannot parse or map to a decision is allowed silently, so a
malformed payload is indistinguishable from a clean one and the report still reads as guarded.

Fixed: both paths - a payload that cannot be read (`_unreadable_payload`) and a payload whose shape
is not mapped (`_unmapped_payload`) - still allow the call, because denying every call from a host
whose shape changed is an outage, but each now records a degraded event with a reason. A degraded
event newer than the last proof downgrades the verdict to `NOT PROVEN` with that reason, so the
session that hit the hole is not covered by an older proof. A degraded event never upgrades
anything.

Verified: `tests/test_trust_readiness.py::DegradedPayloadTests`.

The payload read is also bounded now (`MAX_HOOK_PAYLOAD_BYTES`, 8 MiB, overridable with
`HOOKBRAKE_MAX_PAYLOAD_BYTES`). A payload over the bound is not read in full: the call is refused with
`[hookbrake:payload-too-large]` naming the bound and the variable, and the degraded event is recorded, so an
oversized payload cannot pass as an unchecked call.

Verified: `tests/test_trust_readiness.py::PayloadSizeTests` - a payload under the bound is read; an oversized one
raises before draining the stream; the bound is configurable and ignores junk; the hook refuses with code 2,
prints the reason and records the degraded event.

## HB-06 - Retry breaker can mistake legitimate work for a stall

`partially verified`.

The audit's objection: the breaker can block legitimate work, because an outcome it never observed is
treated like a failure, a workspace change it cannot see looks like no change, and the block text
asserted "zero workspace changes" as if it had seen that.

Fixed (commit `ca1c41d` follows the same branch): the block now says what it knows. Calls in the
trailing run whose exit status HookBrake never observed are counted and named ("N of those calls had
no observed exit status, so this may be legitimate work HookBrake could not see rather than a
stall"), observed failures are named as failures, and an unreadable workspace fingerprint is stated
as "the workspace state could not be read, so a change between the calls cannot be ruled out" instead
of "zero workspace changes". The block also names the override: `max_identical_retries` in
`~/.hookbrake/config.toml`, with its current value. Polling keeps its own higher limit.

Verified: `tests/test_trust_readiness.py::LoopBreakerHonestyTests` - an unobserved outcome is not
reported as a failure; observed failures are; an unreadable workspace state is named; the override is
named.

**Open:** the measurement half - false blocks in realistic sessions - needs real sessions and is not
done. Fingerprint cap hits are not surfaced separately.

## HB-03, HB-04, HB-05 - deferred with rationale

These three are the ones where the honest answer is not a patch.

- **HB-03 (firewall coverage and threat model).** The audit asks for a regression matrix -
  destructive intent, safe lookalikes, aliases, path variants, quoting, nested invocations,
  protected paths, branch policies - with false positives and false negatives reported separately,
  and for the product never to advertise adversarial containment from regex rules. The repository
  already carries `tests/attack_corpus/` with an allowed/denied split, and the README already
  states the threat model as common accidents by an agent trying to follow instructions, listing
  what still gets through. Re-deriving the full matrix and reporting false positives separately is
  a piece of work in its own right and was not completed in this pass. Nothing was changed to make
  the coverage look better.
- **HB-04 (secret protection incomplete and host-dependent).** Needs a data-path map of every
  surface a secret can travel through, and canary tests per surface, plus a plain statement of the
  surfaces where protection does not apply. Not done in this pass.
- **HB-05 (wrapper semantic fidelity).** Needs differential tests of wrapper versus underlying
  command, and a named behaviour for each case where they differ. Not done in this pass.

Deferring is recorded here so that no later reader mistakes silence for coverage. None of these
three should be described as verified anywhere until its tests exist.

## What this pass did not do

- The full test suite was not run to completion. The focused suites that changed were run and are
  green (`tests/test_trust_readiness.py` and `tests/test_hostcheck.py`, 32 tests). A merge to
  `main` still requires `sh scripts/preflight.sh` green on a full run.
- No live host enforcement was exercised, on any host, in any form.
- No release was cut from this branch.
