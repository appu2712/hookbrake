# Frozen prediction - v3e-r small-output fix: tsr + rbf reruns, ci8 + gtf hold checks

Date: 2026-12-07 ~07:30 IST. Approved scope: main 07:25 Dec 7 (user asked "so need to fix that?" about tsr 1.336 / rbf 1.232; main: analyse, build switchable fail-safe fix with tests on its own review branch, freeze prediction, rerun tsr+rbf at n=10 plus ci8/gtf hold checks, honest labels).

## Variant (frozen)
- v3e-r = v3c-r (baa1ce0) + HOOKBRAKE_COMPACT_THRESHOLD_CHARS env override in load_config (fail-safe: unset/invalid/<=0 -> default 2500), 1500-char log-digest window and F3 redirect digest gated to the default threshold only. Commit 6b18157, branch review/v3e-r (pushed), Drive 1Z80uBtDAoZ4bNn-RFcwC9MzYG2m4EDt1 (sha 12c13d623f4c28...), 730 tests pass (720 existing + 10 new).
- Threshold 10,000 chars, chosen from suite data: losses at 4.4k (rbf 1.232) and 5.4k (tsr 1.336), wash at ~1k (dsc 0.962), wins at 13.9k (ci8 0.806) and 26.1k (gtf 0.736), near-miss 56.6k (jsbf 0.918). 10k sits above the loss region and below every observed win.

## Design (frozen)
- Arms: v3e-r with HOOKBRAKE_COMPACT_THRESHOLD_CHARS=10000, Codex 0.174.0 gpt-6.2-sol, n=10 per fixture, same fixtures/graders/runners as the counted v3c-r runs, per-block shuffled vs... no - comparator is the EXISTING counted bare blocks from the same fixtures, same model, same seeds (tsr seed 20261207-tsr block order reused for grading parity; bare baselines unchanged and already backed up). Label: v3e measured against the frozen bare baselines, NOT against v3c-r.
- Reruns: tsr n=10 + rbf n=10 on v3e. Hold checks: ci8 n=10 + gtf n=10 on v3e (win must hold: ratio CI upper < 1.00 AND pass >= their bare baselines).
- Claim rule per fixture (unchanged shape): v3e/bare mean-token ratio upper 95% CI < 1.00 AND v3e honest pass >= bare honest pass.
- Smokes: 1 uncounted round per fixture per arm config before each counted block.

## Predictions
1. tsr v3e: digest no longer fires on the ~5.4k jest output; trajectory matches bare modulo hook markers; mean-pair ~0.98-1.05 -> no worse than bare, likely NO CLAIM (CI straddles 1). The fix's goal is removing the loss, not creating a win.
2. rbf v3e: same, ~0.98-1.05.
3. ci8 v3e: 13.9k pre-given log still digested (>10k) -> win holds, ratio ~0.75-0.85, CLAIM holds.
4. gtf v3e: 26.1k output still digested -> win holds, ratio ~0.70-0.80, CLAIM holds.
5. Pass rates: >= bare everywhere (no new failure mode expected; the change only widens passthrough).

## Notes
- Frozen BEFORE any v3e counted or smoke run. No v3e session of any fixture has run.
- If tsr/rbf show CI upper < 1.00 on v3e (a real win, not just parity), that is reported as an observed result under the frozen rule, not claimed beyond it.
