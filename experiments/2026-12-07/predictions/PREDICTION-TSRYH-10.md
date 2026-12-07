# PREDICTION-TSRYH-10 — tsr yield-hint CLAIM test n=10, frozen before any counted run

Frozen at: 2026-12-07 ~15:36 IST, before any tsryh10 counted run.
Ordered by main 15:35: n=10 tsr yhint claim test after yh10, same rules, fresh bare
interleaved, before v4 ci8. Upgrades the V42TSR pilot hint (yhint 0.880 CI(0.744,1.017)
n=5, polls 2.0 vs bare 4.0) to the claim bar on tsr (zod ts-regression, jest).

## Design
ONE batch, tsr only, solo, n=10 per arm, arms interleaved per block (fresh ORDER seed
20261207-tsryh10):
- bare: no hook.
- yhint: PreToolUse hook emitting additionalContext: pass yield_time_ms 30000 on
  build/test commands (identical hint text to PREDICTION-V42 / PREDICTION-YHINT-10).
  No wrapper, no digest.

## Frozen rule (the claim bar, unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, vs the
SAME-batch bare. Parity when CI includes 1.00. Anything else NO CLAIM, reported as
measured. A rule change after this freeze = a NEW frozen prediction before any run.

## Predictions
- S1: yhint mean-pair vs same-batch bare 0.78-0.93. CLAIM predicted possible.
  Basis: V42TSR pilot 0.880 n=5; mechanism (poll removal) is baseline-independent.
- S2: yhint empty polls <= bare - 1.0/round. Basis: pilot 2.0 vs 4.0; bare tsr model
  passes yield_time_ms:1000 on jest by itself, so the poll waste is structural.
- S3: model passes yield_time_ms 30000 on jest/test commands in >= 6 of 10 yhint
  rollouts (verified in rollout inputs; pilot was 5/5).

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this doc
(zod ts-regression, npx jest --config ./configs/ts-jest.config.json); per-round
saved/lost + priced cost (gpt-6.2-sol $2.00/$0.10/$10.00); backup -> Drive +
download-hash verify; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text. Rule changes require a NEW frozen prediction.
