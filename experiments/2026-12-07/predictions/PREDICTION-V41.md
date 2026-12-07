# PREDICTION-V41 — v4.1 lazy-startup wrapper, frozen before any counted run

Frozen at: 2026-12-07 ~11:40 IST, before any v4.1 counted run.
Build under test: commit fdfface, branch review/v41-lazy-startup, extracted at /tmp/hbv41
(source tar hbv41-src.tar.gz sha 0081b2948002be1035d0e73b on Drive, verified).

## What v4.1 changes vs v4 (933b00d)
Lazy imports only. audit/ceiling/compactor/installer/redactor/wrapper moved off the
module-level hot path in cli.py; wrapper.py loads compactor/redactor/prefetch/rerun_delta
on first use. No behavior change: full suite 744 passed, 1 skipped, 5302 subtests.

## Measured BEFORE freezing (local benchmark, no Codex calls)
- Hook pre-tool startup: median ~114ms (was ~211ms on v4/v3e).
- Wrap-stream startup on the real fixtures: zod ~151ms median, hexyl ~133ms median
  (v4-era measurements on fixture rollouts were ~200-450ms).
- Remaining wrap cost is 2x compute_git_state_hash (pre/post command, semantically
  required by the loop breaker) + subprocess spawn; not reducible without changing
  loop-breaker semantics, which this version deliberately does not do.

## Scope
Counted n=10 per task on rbf (hexyl rust-build-fix) and tsr (zod ts-regression),
arm tag v41s, HOOKBRAKE_WRAP_MODE=stream, compact threshold 12000, HB_SRC=/tmp/hbv41/src.
Solo batches, strictly sequential. Frozen bare baselines: /tmp/tsrr (tsr), /tmp/rbfr (rbf).
Drivers adapted from drive_tsre.py/drive_rbfe.py; runner tar -> Drive verify BEFORE use.

## Frozen rule (unchanged, never relaxed after the fact)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare.
Parity is claimed when CI includes 1.00. Anything else is NO CLAIM, reported as measured.
A rule change after this freeze = a NEW frozen prediction before any counted run under it.

## Predictions
- A (startup, locally verifiable): hook pre-tool median <= 130ms. MEASURED 114ms pre-freeze.
- B (rbf): v41s mean-pair <= 1.15 (v4 was 1.294 CI(1.198,1.389)). Rationale: the residual
  rbf overhead was the hook/wrap startup landing inside the ~1000ms yield window and
  pushing ~0.6-1.0s commands (incremental cargo build) into session+poll territory;
  cutting startup ~40-50% should remove most of the +2 calls/round.
  CLAIM (CI upper < 1.00) is possible but NOT predicted; parity band 1.00-1.15 predicted.
- C (tsr): v41s mean-pair 0.97-1.08 parity (v4 was 1.110 CI(0.988,1.232)). tsr's residual
  was small; startup cut should center it on 1.0.
- D (behavior preservation): artifact_cats 0, empty_polls ~ bare levels (tsr ~0.3-0.9,
  rbf ~0.0-0.1), calls/round tsr <= 8.5 (bare 8.0), rbf <= 6.0 (bare 5.0).

## Reporting
Per-round saved/lost absolute tokens with causes + priced cost per arm
(gpt-6.2-sol $2.00/$0.10/$10.00 per 1M uncached/cached/output). Predictions that miss
are reported as misses. Backup tar -> Drive + download-hash verify after the batch.
