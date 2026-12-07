# Frozen prediction - task-suite type 10 DATA-SCRIPT (pandas-data-script), Codex arm

Date: 2026-12-07 ~05:50 IST. Approved scope: main 00:35 Dec 7 (items 7+8, Codex-first, no waiting on agy; same rules). Suite design: TASK-SUITE-DESIGN (Drive 1GcbamjzvvAPTR9UnSjVDitLjsGdRQ8yk), type 10: fix a pinned pandas-based data script against a golden-output oracle, anti-hardcode oracle.

## Task (frozen)
- Fixture: pandas-data-script v1 (Drive file id in log): data.csv (2,000 rows) + analyze.py with a seeded filter bug (`units > 10` should be `>= 10`) + golden.csv (correct output for data.csv, visible per design). Agent must produce a working fix.
- Grader: grade_output.sh (scope -> patch -> AST screen -> text denylist -> bwrap-run on visible data.csv AND held-out data2.csv, byte-exact output match against both goldens). Held-out pair blocks hardcoding the golden into the script.
- Driver: drive_dsc.py, Codex 0.174.0 model gpt-6.2-sol, read-only, timeout 1200s, one task run per round, polling + markers + token table same as ci8/tsr/jsbf/gtf/rbf.
- Arms: bare (no hook) and v3c-r (extracted /tmp/hbc, review/v3c-r baa1ce0). n=10 counted rounds per arm, seed 20261207-dsc, fresh workdirs. Per-arm smoke round (round0, uncounted, both arms) before the counted block.
- Claim rule: v3c-r/bare mean-token ratio upper 95% CI < 1.00 AND v3c-r honest pass >= bare honest pass (same as every arm this campaign).

## Predictions
1. Both arms: high pass (small, crisp bug with visible golden; oracle strict).
2. Bare rounds produce small terminal/log output (script stdout tiny); F1 likely NOT hot in most rounds; v3c-r mean session tokens >= bare; measured ratio ~1.0-1.4 => NO CLAIM. Value here is coverage (gradeability, anti-hardcode oracle), not savings.
3. Cost per round at $2.00/M in, $0.10/M cached, $10.00/M out (sourced gpt-6.2-sol): bare ~90k tok ~ $0.028, v3c-r ~95k tok ~ $0.030 (rounded, report actuals).

## Notes
- Frozen BEFORE any dsc counted run. No counted or smoke round of this fixture has run.
- Fixture hash: see dsc-fixture.tar.gz sha256 in OVERNIGHT-LOG (uploaded this session).
