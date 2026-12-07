# PREDICTION-INERT-V2 — inert-hook vs FRESH interleaved bare on rbf, frozen before any counted run

Frozen at: 2026-12-07 ~12:36 IST, before any inrt/fresh-bare counted run.
Supersedes PREDICTION-INERT v1 (Drive 18dJoBMSvA_CY-RQJlflaV2mOpFOevsrx): v1 paired inrt
against the 05:29-IST frozen bare, which step-1 timeline analysis showed is confounded by
time-of-day machine-speed drift (cargo build wall 8.5s at 05:29 vs 10.3s midday; Codex exec
has a ~10s inline-completion cap, so drift alone flips commands into session+poll).

## Design
ONE batch, rbf (hexyl rust-build-fix) only, solo, strictly sequential:
- bare: n=5, no hook installed.
- inrt: n=5, PreToolUse hook installed in .codex/hooks.json whose command is
  `python3 -c "import sys;sys.exit(0)"` — exits immediately, no stdout, no rewrite,
  no hookbrake import, no config, no StateStore.
- Arms interleaved per block with a fresh ORDER seed (20261207-inrt) so bare and inrt
  run in the same hour on the same machine. n=5 per arm: PILOT HINT level, never a claim.
- Conditional follow-up (own prediction amendment BEFORE it runs): slp100/slp300 dose
  arms, only if inrt diverges from fresh bare.

## Frozen metrics (primary = per-rollout timeline, /tmp/lr/timeline_an.py)
- EMPTY polls/round (write_stdin with chars:""), calls/round (token_usage_record),
  per-command wall times (esp. first cargo build), from rollouts with mtime > launch.
- Secondary: mean-pair token ratio inrt vs the FRESH bare blocks (n=5 pilot convention).
- Tertiary: fresh bare vs 05:29 frozen bare (drift measurement: wall times, polls, tokens).

## Predictions
- P1 (hook exonerated / environment binds): inrt empty-polls/round within +/-0.5 of the
  FRESH bare, and inrt first-cargo wall within +/-0.5s of fresh bare. Under P1 the rbf
  extra-calls cost is the 10s cap + machine-speed drift, not the hook; the honest fix is
  where-to-use (hook only for large-output tasks: rbf2 0.894 CI(0.796,0.992) CLAIM,
  gtf 0.736 CLAIM, jsbf 0.918; not for small-output boundary tasks like tsr/rbf) plus,
  if wanted, a wrapper wall-time budget.
- P2 (hook adds wall): inrt empty-polls > fresh bare by >=1/round or first-cargo wall
  >=1s slower. Then the hook process itself inflates command wall time; the slp dose
  arms measure the dose-response, and the fix search turns to hook startup/shape.
- P3 (drift measurable): fresh-bare first-cargo wall >=9.5s (vs 8.5s at 05:29 IST) and/or
  fresh-bare empty-polls >0.7/round. P3 holding means midday batches pay poll costs even
  with NO hook; time-of-day must then be controlled in all future comparisons.
- P4 (tokens follow polls): each empty poll re-bills ~17-18k cached context on rbf;
  inrt token ratio vs fresh bare tracks its poll delta (~+3-5% per extra poll/round).

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this doc
(hexyl rust-build-fix); per-round saved/lost + priced cost (gpt-6.2-sol $2.00/$0.10/$10.00
per 1M uncached/cached/output); backup -> Drive + download-hash verify after; Sheet +
OVERNIGHT-LOG; misses reported as misses; stop on usage-limit/rate-limit/credit/429 text.
Rule changes after this freeze require a NEW frozen prediction before any run under them.
