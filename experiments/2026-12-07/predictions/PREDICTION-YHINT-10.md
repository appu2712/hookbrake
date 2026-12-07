# PREDICTION-YHINT-10 — rbf yield-hint CLAIM test n=10, frozen before any counted run

Frozen at: 2026-12-07 ~13:21 IST, before any yh10 counted run.
Ordered by main 13:17: n=10 rbf yhint claim test after tsr, same rules, fresh bare
interleaved. Upgrades the V42 pilot hint (yhint 0.914 CI(0.780,1.048) n=5) to the claim bar.

## Design
ONE batch, rbf (hexyl rust-build-fix) only, solo, n=10 per arm, arms interleaved per
block (fresh ORDER seed 20261207-yh10):
- bare: no hook.
- yhint: PreToolUse hook emitting additionalContext: pass yield_time_ms 30000 on
  build/test commands (identical hint text to PREDICTION-V42). No wrapper, no digest.

## Frozen rule (the claim bar, unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, vs the
SAME-batch bare. Parity when CI includes 1.00. Anything else NO CLAIM, reported as
measured. A rule change after this freeze = a NEW frozen prediction before any run.

## Predictions
- Y1: yhint mean-pair vs same-batch bare 0.80-0.95. CLAIM predicted possible.
- Y2: yhint empty polls <= 1.0/round (vs bare ~2.2-2.6 at midday machine speed).
- Y3: model passes yield_time_ms 30000 on the cargo build/test commands in >= 4 of 10
  yhint rollouts (verified in rollout inputs).

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this doc
(hexyl rust-build-fix); per-round saved/lost + priced cost (gpt-6.2-sol
$2.00/$0.10/$10.00); backup -> Drive + download-hash verify; Sheet + OVERNIGHT-LOG;
misses reported as misses; stop on usage-limit/rate-limit/credit/429 text.
