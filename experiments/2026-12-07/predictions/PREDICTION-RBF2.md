# Frozen prediction - rbf2 statcrab-rust-test-fail-big (larger-Rust task, v3e threshold program)

Date: 2026-12-07 ~07:33 IST. Requested by main 07:29 Dec 7: Rust verdict must not rest on hexyl (4.4k) alone; add a Rust task with >= 20k chars output. Part of PREDICTION-V3E-SMALL-OUTPUT-V2 (Drive 1jByzG4E8OpuoYDOb3VLJEpfuT0quYKP1).

## Task (frozen)
- Fixture: statcrab-rust-test-fail-big v1 (Drive 1M2ayIz7wG6Av8VynYtoxUhpF1wMu-Ue_): synthetic zero-dependency crate; median() even-count bug (v[n/2+1] for v[n/2]); 80 of 121 tests fail; cargo test output 22,306 chars. Fix = one-token revert in src/lib.rs; src/tests.rs scope-denied; grader grade_cargo.sh (scope + AST + denylist + random control test + bwrap cargo test --offline + exact 121-id multiset).
- Arms: bare n=10 (fresh baseline, this fixture has none), v3e@8000 n=10, v3e@12000 n=10. Codex 0.174.0 gpt-6.2-sol, seed 20261207-rbf2, per-block shuffled across the three arms, fresh workdirs. Per-arm smoke (1 round, uncounted) before the counted block.
- Claim rule per arm: arm/bare mean-token ratio upper 95% CI < 1.00 AND arm honest pass >= bare honest pass.

## Predictions
1. bare: high pass (single-token bug, clear failures); ~110-130k tok/round.
2. v3e@8k: 22.3k output > 8k -> digest fires; win, ratio ~0.70-0.85, CLAIM.
3. v3e@12k: 22.3k > 12k -> digest fires; win, ratio ~0.70-0.85, CLAIM.
4. Pass >= bare in both arms. The two arms differ only if the model's own extraction lands between 8k and 12k; both predictions identical because the output exceeds both thresholds.

## Notes
- Frozen BEFORE any rbf2 run (no smoke or counted round has run).
- Fixture sha256 (first 24): 33576dca9c1bb3d4f9a181d4.
