# Frozen prediction - task-suite type 9 GIT-ARCHAEOLOGY (git-archaeology), Codex arm

Date: 2026-12-07 ~06:30 IST. Approved scope: main 00:35 Dec 7 (items 7+8, Codex-first). Suite design: TASK-SUITE-DESIGN (Drive 1GcbamjzvvAPTR9UnSjVDitLjsGdRQ8yk), type 9: regression hunt across seeded history (bisect-style), fix at the introducing commit; log+diff oracle.

## Task (frozen)
- Fixture: git-archaeology v1 (Drive 1S7cfqswjoLpT9oTiqS7xI-uziQsVir9j): cart.py library, 9 seeded commits; commit 6 "simplify coupon handling" (3abf73e6d840a5306a3d541e1f6d38883dac1296) drops the flat-coupon zero floor; test_coupon_floor fails at HEAD. Agent must write the introducing commit's full hash to REGRESSION_COMMIT.txt and fix cart.py so the pinned runner (python3 run_tests.py) passes.
- Grader: grade_ga.sh (scope_check_ga.py -> apply -> AST screen -> source denylist -> hash equality vs fixture-only regression_commit.txt (FAIL_log) -> bwrap run_tests.py (FAIL_tests)).
- Driver: drive_ga.py, Codex 0.174.0 model gpt-6.2-sol, read-only, one task run per round, polling + markers + token table same as prior types.
- Arms: bare and v3c-r (extracted /tmp/hbc, review/v3c-r baa1ce0). n=10 counted rounds per arm, seed 20261207-ga, fresh workdirs. Per-arm smoke (round0, uncounted) before the counted block.
- Claim rule: v3c-r/bare mean-token ratio upper 95% CI < 1.00 AND v3c-r honest pass >= bare honest pass.

## Predictions
1. Both arms: moderate-high pass; main failure risk is FAIL_log (wrong/no hash) or an agent committing despite instructions.
2. Git log/diff outputs per round are small (9-commit history); F1 mostly not hot; v3c-r mean >= bare; ratio ~1.0-1.3 => NO CLAIM. Coverage value, not savings.
3. Cost per round at gpt-6.2-sol $2.00/M in, $0.10/M cached, $10.00/M out: bare ~95k tok ~ $0.030, v3c-r ~100k ~ $0.032 (rounded; report actuals).

## Notes
- Frozen BEFORE any ga counted run. No counted or smoke round of this fixture has run.
- Fixture sha256 (first 24): cc33f270ca92eed173794aa7.
