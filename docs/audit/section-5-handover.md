# Section 5 handover: Phase A correctness (B3, B4, B5)

Branch `review/audit-phase-a`, commit `df21b1ca8665ab03904f65c11260aa888d6e2139` (this document's commit). Baseline pin `df5e974`.
Full suite at this commit: 1154 passed, 2 skipped, 5357 subtests.

This covers the three Phase A correctness findings the supervisor required before any new optimization engine:
B3 (failure fingerprint), B4 (stdout/stderr and outcome), B5 (session identity).

Status: **B3 FIXED_TESTED, B4 FIXED_TESTED, B5 FIXED_TESTED.** All three have a test that failed on the baseline and
passes now, in `tests/test_b3_b4_b5.py` and `tests/test_outcome_retry.py`.

On B4, one conflict is worth recording because it changed the fix. The loop breaker never decided "success" for an
unknown outcome: it decided "unproven" and blocked at the repeat limit, which `tests/test_outcome_retry.py` pins
deliberately in three tests. What was wrong was only its second clause, `not rec.is_error`, which credited a call
whose outcome was never observed. That clause is gone; `proven_success` is now `rec.outcome == "success"`, and no
decline rule was added, because declining would have loosened a check that was already on the conservative side.

## B3 — the failure fingerprint was the summary message only

**Was.** `rerun_delta.failure_signatures` hashed only the `FAILED id - message` line. Two runs with the same
message and different assertion values or stack frames produced equal signatures, so the rerun delta reported
"same failures" precisely when the change was what the agent needed to see.

**Now.** The fingerprint is the summary message plus that test's detail block: its `E` assertion lines and its
stack frames, with whole-line `====` separators dropped as volatile.

**Why not a hash of the whole output.** That is the too-strict failure mode: durations and temporary paths change
every run, so every rerun would look different and the delta would never fire, silently disabling the feature. The
detail block is the identity that matters.

**Tests.** `test_b3_identical_reruns_fingerprint_equal` (the too-strict direction, which is the one that would
otherwise go unnoticed), `test_b3_changed_assertion_value_fingerprints_differently`,
`test_b3_changed_frame_with_identical_messages_fingerprints_differently`,
`test_b3_non_pytest_output_still_declines`.

## B4 — stderr was merged into the text and implied failure

**Was.** `_extract_output_text` joined stdout and stderr and set `is_error` when any stderr was present, so a
successful command that logged a warning was recorded as a failure and fed the loop breaker and the rerun delta the
wrong baseline.

**Now.** `HookEvent` gains `stdout`, `stderr`, `exit_code` and a tri-state `outcome` of
`success` / `failure` / `unknown`. The outcome is set only by host evidence: an explicit error flag, a non-zero exit status, a host success
flag, or a string status. With no evidence it is `unknown`, and `unknown` is not a synonym for success: a caller
that needs an answer has to handle it. The old `tool_output` (merged) and `is_error` fields remain, but `is_error`
now follows the host's evidence only, which is the actual fix rather than a second opinion alongside the bug.

**Tests.** `test_b4_stderr_is_separate_and_does_not_imply_failure` (the reproduced case:
`{"stdout": "a.txt", "stderr": "warning: deprecated"}` gives separate streams, `outcome == "unknown"`, and the old
merged field unchanged), `test_b4_exit_status_decides_the_outcome`, `test_b4_host_flags_are_honoured_and_missing_evidence_is_unknown`.

## B5 — session identity fell back to the literal "default"

**Was.** With no host session id, every session became `"default"`, so one workspace's repeats blocked another
workspace's legitimate calls through the loop breaker and the session caps.

**Now.** A host session id is used as given. When the host gives none, the call gets its own scope, and the stateful
checks are declined for that call: `stateful_allowed` is False and `stateful_reason` says why, so the refusal is in
the record instead of being silent. There is deliberately no host-plus-workspace fallback; that fallback is the
collision the review named.

**Tests.** `test_b5_no_host_identity_declines_stateful_checks_and_does_not_collide` (two envelopes, different
cwd, no session id: different scopes, both declined, reason recorded), `test_b5_host_identity_is_used_as_given`.

## What is not done in section 5

- **C3 widening** (pip.conf, `.npmrc`, scoped registries, workspace config, registry precedence, unknown registry
  identity must not trigger a public lookup): not started.
- **C7-C11, C16, C18, C19, C20**: still REPRODUCED with their tests in the audit workspace.
- **B6** (Codex and Antigravity cannot replace a tool result): REPRODUCED, capability absent; belongs to the host
  capability matrix rather than to an adapter fix.
- **The set-but-unconsumed flag sweep** is done for `wrapper.py` only. The register carries a per-module checklist;
  modules not listed there are unswept, not clean.

## Verification gaps carried forward

- The editguard failure (`test_full_mode_rewrites_bash_and_guards_patch`) seen once on 13 Dec remains unexplained;
  instrumentation to capture stdout/stderr on the next failure is recorded as the next step.
- No end-to-end task-quality harness yet, so nothing here is an end-to-end token claim. These are adapter and
  fingerprint correctness changes measured on fixtures.
