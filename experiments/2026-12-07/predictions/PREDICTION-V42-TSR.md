# PREDICTION-V42-TSR — tsr re-check: v41s + yield-hint vs interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-07 ~13:20 IST, before any v42-tsr counted run.
Ordered by main 13:16 (user asked "is it proven? and what about typescript?").
Same design as PREDICTION-V42 (Drive 1kkl1bTCRpH66cYxZrTF7c43D9c1d_0dR) but on tsr
(zod ts-regression, jest). tsr's frozen bare ran 01:06 IST, so every earlier tsr
hook-arm ratio (v3c-r 1.336, v4 1.110, v41 1.147, pasv 0.995) is drift-suspect and
treated as WITHDRAWN for hook-cost purposes until this same-batch measurement.

## Design
ONE batch, tsr only, solo, n=5 per arm, arms interleaved per block (fresh ORDER seed
20261207-v42tsr), PILOT HINT level:
- bare: no hook.
- v41s: full v4.1 stack (HB_SRC=/tmp/hbv41/src, commit fdfface, stream, threshold 12000).
- yhint: PreToolUse hook emitting additionalContext: pass yield_time_ms 30000 on
  build/test commands (identical hint text to PREDICTION-V42).

## Frozen metrics (primary = per-rollout timeline, /tmp/lr/timeline_an.py)
Empty polls/round, calls/round, per-command walls, yield_time_ms presence in yhint exec
calls, per-arm token sums, mean-pair ratios vs SAME-batch bare.

## Predictions
- T1 (parity for the full stack): v41s mean-pair vs same-batch bare 0.93-1.08.
- T2 (hint cuts tsr's polls): yhint empty polls <= bare - 1.0/round. tsr bare polls 3.8
  (jest runs always open sessions), so there is real poll waste to cut.
- T3 (hint pays): yhint token ratio vs same-batch bare 0.80-0.97.
- T4 (fallback, reported as measured): if the model does not pass yield_time_ms on jest
  commands, yhint ~ v41s; then the hint text needs jest-specific wording (own amendment).

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this doc
(zod ts-regression, npx jest --config ./configs/ts-jest.config.json); per-round
saved/lost + priced cost (gpt-6.2-sol $2.00/$0.10/$10.00); backup -> Drive +
download-hash verify; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text. Rule changes require a NEW frozen prediction.
