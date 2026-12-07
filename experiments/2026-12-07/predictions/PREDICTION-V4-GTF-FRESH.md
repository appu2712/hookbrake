# PREDICTION-V4-GTF-FRESH — v4 stream on gtf with interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-07 ~13:15 IST, before any v4-gtf counted run.
Amends the gtf part of PREDICTION-V4-STREAM (Drive 1AKESQ55R3KvjYt8AeKZWVa5IBiQE7CHE)
per main 12:50: every batch gets an interleaved fresh bare because early-morning frozen
baselines are drift-confounded (INRT: fresh-vs-05:29 bare = 1.312 CI(1.156,1.468) on rbf).

## Design
ONE batch, gtf (Go test-fix, ~26.1k output — above the digest-win boundary) only, solo,
n=10 per arm, arms interleaved per block (fresh ORDER seed 20261207-v4gtf):
- bare: no hook.
- v4s: v4 stream-cutoff (HB_SRC=/tmp/hbv4/src, commit 933b00d, stream mode,
  threshold 12000).
Primary comparison: v4s vs SAME-batch bare. Secondary: both arms vs the old frozen
/tmp/gtfr bare (drift measurement, reported, not claimed against).

## Frozen rule (unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, computed
against the SAME-batch bare. Parity when CI includes 1.00. n=10 is the claim bar.
A rule change after this freeze = a NEW frozen prediction before any counted run.

## Predictions
- R1 (digest wins, drift-controlled): v4s mean-pair vs same-batch bare 0.75-0.92
  (same band as PREDICTION-V4-STREAM's gtf expectation; the digest of the ~26.1k output
  is the mechanism and is baseline-independent). CLAIM possible under the frozen rule.
- R2 (no poll tax on gtf): v4s empty polls ~ bare level (+/-0.5/round); gtf's go test
  commands run long (always session), so the 10s yield boundary is not the driver here;
  the win must come from the digest replacing the raw 26.1k re-bill.
- R3 (drift visible if present): same-batch bare vs old frozen bare ratio reported;
  if it is far from 1.0, that quantifies gtf's own drift.

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this doc
(Go test-fix task); per-round saved/lost + priced cost (gpt-6.2-sol $2.00/$0.10/$10.00
per 1M uncached/cached/output); backup -> Drive + download-hash verify after; Sheet +
OVERNIGHT-LOG; misses reported as misses; stop on usage-limit/rate-limit/credit/429 text.
