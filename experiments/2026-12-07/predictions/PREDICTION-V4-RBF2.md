# PREDICTION-V4-RBF2 — v4 stream on rbf2 with interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-07 ~14:05 IST, before any v4-rbf2 counted run.
Queue position per main 13:17: last of the v4 queue, after tsr re-check (v42tsr),
yh10, and v4 ci8. Every batch gets an interleaved fresh bare because cross-hour
baselines are drift-confounded (INRT: fresh-vs-05:29 bare = 1.312 CI(1.156,1.468)
on rbf).

## Design
ONE batch, rbf2 (second Rust build-fix, cargo build near the 10s yield boundary)
only, solo, n=10 per arm, arms interleaved per block (fresh ORDER seed
20261207-v4rbf2):
- bare: no hook.
- v4s: v4 stream-cutoff (HB_SRC=/tmp/hbv4/src, stream mode, threshold 12000).
  NOTE: v4s has NO yield-hint (that is v4.2/yhint, tested separately in yh10).
Primary comparison: v4s vs SAME-batch bare. Secondary: both arms vs the rbf2v fresh
bare from 11:xx (reported context, not claimed against).

## Frozen rule (unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, computed
against the SAME-batch bare. Parity when CI includes 1.00. n=10 is the claim bar.
A rule change after this freeze = a NEW frozen prediction before any counted run.

## Predictions
- B1 (roughly parity, wide band): v4s mean-pair vs same-batch bare 0.85-1.05.
  Basis: V42 fresh rbf showed v41s 0.914 CI(0.807,1.021) vs same-hour bare;
  rbf2's corrected suite claim 0.894 used v3e8's digest on its own bare. v4s adds
  the stream wrapper (~free) but no yield-hint, so a modest poll tax can eat the
  digest win on boundary builds. CLAIM possible but not expected to be strong.
- B2 (poll tax present without yield-hint): v4s empty polls >= bare +0.5/round on
  blocks where cargo build crosses 10s (machine-speed dependent). This is the
  mechanism yh10's yield-hint arm is designed to remove; B2 is the control
  measurement for it.
- B3 (drift visible if present): same-batch bare vs rbf2v bare ratio reported.

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this
doc (Rust build-fix task); per-round saved/lost + priced cost (gpt-6.2-sol
$2.00/$0.10/$10.00 per 1M uncached/cached/output); backup -> Drive + download-hash
verify after; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text.
