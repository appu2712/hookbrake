# PREDICTION-V4G - v4g profit-gate stream + yield-hint on rbf2 (statcrab), interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-08 ~11:59 IST, before any v4g2 counted run. Counted runs start only
after the agv4f agy batch finishes (solo rule).
Follow-up to V4FY2 (11:44 today, NO CLAIM 1.013 CI95(0.879,1.147)): the stack was
inert because v4f's F1 size2x gate (24k) held the digest out of rbf2's 22,217-char
cargo outputs - the exact outputs v4rbf2's 0.873 CLAIM came from. User directive
11:46: "you need to configure switches properly". v4g answers both: profit gate +
explicit switch surface.

## Mechanism under test
v4g build (/tmp/hbv4g/src): v4f + two changes, both offline-verified today:
1. digest_gate="profit" (default): compact the held tail, engage ONLY when the digest
   is strictly smaller than the held tail it replaces (compact-then-compare, zero
   model cost). Offline on captured artifacts: 22,217 cargo -> ENGAGE, model-visible
   11,916 (-46%); 13,491 ci8 -> engage at 12,478 < raw; 31,072 incompressible ->
   passthrough-profit; size2x and off switches behave as labelled.
2. Explicit switches (hookbrake.toml + HOOKBRAKE_* env): stream_digest,
   digest_gate (none|size2x|profit), yield_hint; operator-only; invalid values keep
   defaults; every wrapped command writes switches-<session>.json with the effective
   switch state = per-run evidence. Full v4-stream branch suite vs v4g tree: 744
   passed, 1 skipped, 5,302 subtests.
Plus the yield-hint additionalContext hook (claimed mechanism: yh10 0.875, tsryh10
0.807), same as v4fy2.

## Design
ONE batch, rbf2 (statcrab Rust build-fix, same task as v4rbf2/v4fy2) only, solo,
n=10 per arm, arms interleaved per block (fresh ORDER seed 20261208-v4g2):
- bare: no hook.
- v4g: v4g stream@12k profit gate + yield-hint hook.
Arm switch record per run: switches-*.json from the wrapper + hooks.json capture.

## Frozen rule (unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare vs the
SAME-batch bare. Parity when CI includes 1.00. n=10 is the claim bar. A rule change
after this freeze = a NEW frozen prediction before any counted run.

## Predictions
- G1: v4g mean-pair vs same-batch bare 0.75-0.90. Basis: offline the profit gate
  digests the 22,217-char outputs at -46% model-visible (v4rbf2 did 0.873 engaging
  the same outputs; v4fy2 went inert at 1.013 with them passed through). The hint
  costs nothing when builds stay fast.
- G2 (switch evidence): every v4g run dir contains switches-*.json showing
  stream_digest=true, digest_gate="profit", threshold 12000, wrap_mode stream.
- G3 (digest engagement): state.db shows the digest engaged (was_compacted) on the
  big cargo output in >=8/10 v4g runs (vs 0/10 in v4fy2).
- G4 (no poll penalty): v4g empty polls <= bare level (+0.5/round tolerance);
  yield_time_ms:30000 heeded in >=6/10 v4g rollouts.

## Discipline
Solo (after agv4f). Runner tar -> Drive + download-hash verify BEFORE use. Pre-launch
check task.md words vs this doc. Per-round saved/lost absolute tokens + priced cost
(gpt-6.2-sol $2.00/$0.10/$10.00 per 1M uncached/cached/output). Backup -> Drive +
download-hash verify after; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text.
