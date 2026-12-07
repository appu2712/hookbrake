# Frozen prediction v2 - v3e-r small-output fix: TWO threshold arms + larger-Rust fixture

Date: 2026-12-07 ~07:31 IST. Supersedes PREDICTION-V3E-SMALL-OUTPUT (v1, 1wslHHi6w2Uv4WAAlRAc8BBu5jwziMJU-) BEFORE any v3e run of any kind (none has run). Change requested by main 07:29 (user question): (a) at least two threshold arms instead of only 10k; (b) a larger-output Rust task (20k+ chars) so the Rust verdict isn't only hexyl. Same rules otherwise.

## Variant (unchanged from v1)
- v3e-r = v3c-r (baa1ce0) + HOOKBRAKE_COMPACT_THRESHOLD_CHARS env override (fail-safe: unset/invalid/<=0 -> default 2500); 1500 log window + F3 redirect digest gated to default threshold. Commit 6b18157, branch review/v3e-r, Drive 1Z80uBtDAoZ4bNn-RFcwC9MzYG2m4EDt1, 730 tests pass.

## Arms (frozen): TWO thresholds, 8,000 and 12,000 chars
- Chosen from suite data: losses at 4.4k (rbf) and 5.4k (tsr), wins at 13.9k (ci8) and 26.1k (gtf). 8k and 12k bracket the unknown crossover region (5.4k-13.9k); both are above the observed losses and below the observed wins.

## Batches (frozen, in order)
1. tsr: v3e@8k n=10, v3e@12k n=10, vs existing frozen bare (n=10, /tmp/tsrr).
2. rbf: v3e@8k n=10, v3e@12k n=10, vs existing frozen bare (/tmp/rbfr).
3. rbf2 (NEW larger-Rust fixture, built this session; own bare baseline n=10 + v3e@8k n=10 + v3e@12k n=10): synthetic no-dependency crate with ~40 tests; seeded regression breaks ~25 -> cargo test output >= 20k chars. Grader: grade_cargo.sh pattern (scope + AST + denylist + bwrap cargo test, rust toolchain /tmp/lr/rust). Own PREDICTION-RBF2 frozen before any rbf2 run.
4. ci8 hold: v3e@8k n=10, v3e@12k n=10 vs existing frozen bare (/tmp/ci8r).
5. gtf hold: v3e@8k n=10, v3e@12k n=10 vs existing frozen bare (/tmp/gtfr).
- All: Codex 0.174.0 gpt-6.2-sol, same fixtures/graders/runners as the counted runs (HB_DIG arm entry v3e -> /tmp/hbe/src with the env var set in install + run env). Per-fixture smoke (1 round, uncounted) before each counted block. Claim rule per fixture per arm (unchanged shape): v3e-arm/bare mean-token ratio upper 95% CI < 1.00 AND v3e-arm honest pass >= bare honest pass.

## Predictions
1. tsr (5.4k output): both arms pass the output through like bare; mean-pair ~0.97-1.06 at both 8k and 12k; likely NO CLAIM (CI straddles 1); the goal is parity, not a win.
2. rbf (4.4k): same, ~0.97-1.06 both arms.
3. rbf2 (>=20k): both arms digest (20k > 12k); win expected, ratio ~0.70-0.85, CLAIM at both thresholds. This tests that the Rust verdict generalizes beyond hexyl's small output.
4. ci8 (13.9k pre-given log): 13.9k > both thresholds -> digested in both; CLAIM holds ~0.75-0.85.
5. gtf (26.1k): digested in both; CLAIM holds ~0.70-0.80.
6. Pass rates >= bare everywhere; no new failure modes (the change only widens passthrough).

## Notes
- Frozen BEFORE any v3e or rbf2 run. Reported with honest labels: v3e arms measured against existing frozen bare baselines (same fixtures/model; time-separated), rbf2 has its own fresh bare baseline.
