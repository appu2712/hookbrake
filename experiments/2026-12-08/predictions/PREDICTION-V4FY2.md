# PREDICTION-V4FY2 — stacked v4f stream + yield-hint on rbf2, interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-08 ~11:35 IST, before any v4fy2 counted run.
Ordered by user 11:34 IST via main: "Yes do what you think is good" -> ranked-list #1
(stack the two proven mechanisms on rbf2).

## Mechanisms being stacked (each pre-registered and CLAIMED separately)
- v4f stream digest @12k (F1 2x gate + F2 held-tail digest, /tmp/hbv4f/src): v4rbf2
  today 0.873 CI95(0.753,0.993) on this exact task (statcrab).
- yield-hint additionalContext (yield_time_ms 30000 on build/test commands): yh10
  CLAIMED 0.875 CI95(0.752,0.998) on hexyl rbf; tsryh10 today CLAIMED 0.807
  CI95(0.744,0.869) on tsr.
They attack different terms: digest shrinks far-over-threshold cargo outputs; the
hint removes session-poll re-bills when a build crosses the 10s yield boundary
(machine-speed dependent - 0 crossings at 11:11 today, so the hint's marginal
value this batch depends on machine speed at run time).

## Design
ONE batch, rbf2 (statcrab Rust build-fix, same task as v4rbf2) only, solo, n=10
per arm, arms interleaved per block (fresh ORDER seed 20261208-v4fy2):
- bare: no hook.
- v4fy: v4f stream@12k (/tmp/hbv4f/src) + yield-hint additionalContext hook
  (separate PreToolUse entry; verified installed alongside, offline check only).
Primary comparison: v4fy vs SAME-batch bare. Context-only: v4rbf2's 0.873 from
11:11 today (cross-batch, reported, never claimed against).

## Frozen rule (unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, computed
against the SAME-batch bare. Parity when CI includes 1.00. n=10 is the claim bar.
A rule change after this freeze = a NEW frozen prediction before any counted run.

## Predictions
- YS1 (stack wins at least digest-level): v4fy mean-pair vs same-batch bare
  0.75-0.90. Basis: v4f alone did 0.873 here with polls 0; the hint costs nothing
  when builds stay fast and removes poll tax when they do not, so the stack should
  be <= v4f alone on any machine speed.
- YS2 (no poll penalty): v4fy empty polls <= bare level (+0.5/round tolerance).
- YS3 (hint adoption): if any build crosses the 10s boundary, yield_time_ms:30000
  present in >=6/10 v4fy rollouts (verified in exec inputs); if no crossing,
  reported as not triggered (like B2 this morning).

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this
doc (Rust build-fix task); per-round saved/lost + priced cost (gpt-6.2-sol
$2.00/$0.10/$10.00 per 1M uncached/cached/output); backup -> Drive + download-hash
verify after; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text.
