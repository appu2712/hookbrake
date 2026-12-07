# PREDICTION-V4-CI8 — v4 stream on ci8 with interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-07 ~14:05 IST, before any v4-ci8 counted run.
Queue position per main 13:17: after tsr re-check (v42tsr) and yh10, before v4 rbf2.
Every batch gets an interleaved fresh bare because cross-hour baselines are
drift-confounded (INRT: fresh-vs-05:29 bare = 1.312 CI(1.156,1.468) on rbf).

## Design
ONE batch, ci8 (Python test-fix, moderate output) only, solo, n=10 per arm, arms
interleaved per block (fresh ORDER seed 20261207-v4ci8):
- bare: no hook.
- v4s: v4 stream-cutoff (HB_SRC=/tmp/hbv4/src, stream mode, threshold 12000).
Primary comparison: v4s vs SAME-batch bare. Secondary: both arms vs the old frozen
/tmp/ci8r bare (drift measurement, reported, not claimed against).

## Frozen rule (unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, computed
against the SAME-batch bare. Parity when CI includes 1.00. n=10 is the claim bar.
A rule change after this freeze = a NEW frozen prediction before any counted run.

## Predictions
- C1 (digest wins, drift-controlled): v4s mean-pair vs same-batch bare 0.75-0.90.
  Basis: ci8 suite claim 0.806 (v3e12, own interleaved bare, internally valid);
  stream mode measured ~free (INRT inert 0.961 CI(0.773,1.148), stream wrapper
  ~0.1s wall). CLAIM possible under the frozen rule.
- C2 (no poll tax on ci8): v4s empty polls ~ bare level (+/-0.5/round); ci8's pytest
  commands are not the ~10s yield-boundary type that drives extra polls on rbf.
- C3 (drift visible if present): same-batch bare vs old frozen ci8 bare ratio
  reported; if far from 1.0, that quantifies ci8's own drift.

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this
doc (Python test-fix task); per-round saved/lost + priced cost (gpt-6.2-sol
$2.00/$0.10/$10.00 per 1M uncached/cached/output); backup -> Drive + download-hash
verify after; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text.
