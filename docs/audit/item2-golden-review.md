# Item 2: the golden review, in progress

Switching the hook and wrap paths onto the full candidate list changes pinned output in 22 tests. This document is the
working record of that pass: the failing set, the single root cause behind almost all of it, and the plan. Nothing in
this file is landed; the paths are still on their previous behaviour and the suite is green.

## The failing set (measured, commit 1184788 plus the wiring)

```
test_artifact_retrieval::test_artifact_written_0600
test_artifact_retrieval::test_cross_home_miss
test_artifact_retrieval::test_full_roundtrip_byte_exact
test_artifact_retrieval::test_symlink_target_refused
test_digest_size_floor (7 tests, including the two decisive-line tests)
test_feature_matrix::test_baseline_with_no_feature_on
test_feature_matrix::test_every_feature_on_at_once
test_marker_goldens::test_wrap_stdout_handle_mode_golden
test_marker_goldens::test_wrap_stdout_path_mode_golden
test_profit_gate (3 tests)
test_rerun_delta::test_same_then_delta
test_wrap_recovery::test_byte_exact_recovery_except_redacted
test_wrap_retrieve_banner::test_banner_is_first_line_on_wrap_path
```

## The root cause, and why it is not just "the numbers changed"

The diagnostics event renderer wins on size wherever it applies (345 characters against 1,230 for the digest on the
1-fail-59-pass fixture), and it is fact-verified. But it carries **no recovery route**: the digest's payload names an
artifact that holds the raw text, and the renderer's does not. So switching the path onto it does not merely shrink the
payload - it removes the ability to retrieve the full output, which is why the artifact-roundtrip, recovery, banner and
retrieval tests fail together.

That is exactly the case Main's constraint names: the renderer is not clearly better on those payloads, because it trades
a capability for characters. Preferring it would be the smaller number winning over the safer behaviour.

## The plan the review supports

1. Build the renderer candidate **with the same recovery route** the digest has: the fact-verified render plus a pointer
   line naming an artifact that holds the original, verified by the artifact check rather than by the fact check alone.
   Then the two candidates differ only in size, and the smaller one wins without losing anything.
2. Where no artifact exists (no store configured), the renderer is offered only if it loses nothing, which today it
   always does, so it is not offered: the original stays.
3. Re-run the suite with that in place. The goldens that change should then be exactly the ones where the payload got
   smaller with the same recovery route, and every one of them gets a row: payload, before, after, both sizes, the
   verdict, and what was dropped with how it is declared.
4. Land the switch only after that table exists, and only for the rows whose verdict is safe.

## What this does not claim

No live host has been measured, and none of these payloads is a provider token count. The review is about what the model
sees and what it can recover, not about cost.
