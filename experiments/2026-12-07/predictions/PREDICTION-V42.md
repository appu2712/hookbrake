# PREDICTION-V42 — same-hour v41s + yield-hint arm vs fresh bare on rbf, frozen before any counted run

Frozen at: 2026-12-07 ~12:53 IST, before any v42 counted run.
Approved by main 12:50 (turbo). Follows INRT (Drive 1S7VvT4h30QN2chBQ3CDsmrYwbA_u9lqr):
inert hook is FREE (0.961 CI(0.773,1.148) vs same-hour bare); drift vs the 05:29 frozen
bare is 1.312 CI(1.156,1.468); Codex yield_time_ms default 10,000ms verified at
rust-v0.174.0 (unified_exec.rs L85,123-124, MAX 30_000 mod.rs L79-85).

## Design
ONE batch, rbf (hexyl rust-build-fix) only, solo, n=5 per arm, arms interleaved per
block (fresh ORDER seed 20261207-v42), PILOT HINT level:
- bare: no hook.
- v41s: full v4.1 stack (HB_SRC=/tmp/hbv41/src, stream mode, threshold 12000,
  commit fdfface) — same-hour re-measure of the full stack with the drift removed.
- yhint: PreToolUse hook that emits
  {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "<hint>"}}
  where <hint> tells the model to pass yield_time_ms 30000 on build/test commands so
  they finish inline instead of returning a session that needs polling. No rewrite, no
  wrapper, no hookbrake import. (PR #20692 merged; additionalContext strings present in
  the local 0.174.0 binary; runtime acceptance for PreToolUse in 0.174.0 is verified
  empirically by the smoke run: hook error in err.txt = rejected.)

## Frozen metrics (primary = per-rollout timeline, /tmp/lr/timeline_an.py)
Empty polls/round (write_stdin chars:""), calls/round, first-cargo-build wall time,
whether exec calls carry yield_time_ms (grep rollout inputs), per-arm token sums and
mean-pair ratios vs the SAME-batch bare blocks.

## Predictions
- Q1 (drift story confirmed on the full stack): v41s mean-pair vs same-hour bare lands
  0.95-1.10 — the confounded 1.415 collapses to ~parity when the baseline runs same-hour.
- Q2 (hint works): yhint empty polls <= 1.0/round (vs ~2.2-2.8 bare/v41s) AND exec calls
  in yhint rollouts carry yield_time_ms 30000. Mechanism: builds finish inline under the
  raised yield, no session, no poll.
- Q3 (hint pays): yhint mean-pair token ratio vs same-batch bare 0.80-0.95 (each avoided
  poll avoids one full-context re-bill; hint text costs ~60 tokens/call).
- Q4 (fallbacks, reported as measured): if the runtime rejects additionalContext
  (hook error in err.txt) or the model ignores it (no yield_time_ms in its exec calls),
  yhint lands ~ v41s. The next lever would be an updatedInput rewrite that sets
  yield_time_ms directly (own frozen amendment before running).

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this doc
(hexyl rust-build-fix); per-round saved/lost + priced cost (gpt-6.2-sol
$2.00/$0.10/$10.00 per 1M uncached/cached/output); backup -> Drive + download-hash
verify after; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text. Rule changes require a NEW frozen prediction
before any run under them.
