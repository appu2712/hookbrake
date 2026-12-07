# PREDICTION-VN10 (note+digest counted follow-up, Flask-Login, n=10 blocks)
**Status:** FROZEN 23:15 IST Dec 6, 2026, before any vn10 run. Follow-up to the verbosity 4-arm pilot (n=3x4, reported 22:46). Requested by the user via main 23:09 ("okkk yes" to a bigger run; user asked whether note+digest+v3c or v3d is better). Results stay separate from the pilot; nothing here re-uses pilot runs.

## Design
- Task: Flask-Login pack flask-login-werkzeug3-pack-a0457be1 (Drive 1TRrfJeXdej5cxdNs9UNkO6t4gx4zUEz2), task words verbatim /tmp/vb/task-flasklogin.md (sha 8fd238e052bd9ffe672b0d948c8f45efff2eea686c29d1d9d0fd0c4b4e4b59b9), seed pack seed.tgz, grader pack grade_generic.sh (honest pass = grader PASS), target venv /tmp/vb/venv-fl.
- Model: gpt-6.2-sol (Codex CLI 0.174.0 default, confirmed from rollout turn_context). Same model for every run.
- Arms (3), one run per arm per block, 10 blocks, per-block randomized order with fixed seed 20261206-vn10:
  1. bare: no hook.
  2. note+v3d-r: style-note SessionStart from hb-features-v6-0832d18 (Drive 1yu89dkmiEEw-IOyCbAM_N_D3MtXgEYUO, at /tmp/hbf) + digest hook v3d-r fd3a13c (Drive 1Zs_BdODnrHhp2ymS-vYwIHThUd1d0S32, at /tmp/hb review/v3-line). This is exactly the pilot's "both" arm (the pilot's digest came from the same v3-line build).
  3. note+v3c-r: same style-note + digest hook v3c-r baa1ce0 (Drive 1kNUKXvSiZCKyuGFJnNl-D5YcYQJAzECM, at /tmp/hbc, branch review/v3c-r). v3c-r = v3d-r minus the F3 50k size floor, i.e. the frozen v3c semantics (2302b1e, lost in the wipe): redirect-aware birth digest fires for any redirected log <=2MB.
- The only difference between arms 2 and 3 is the digest build (v3d-r vs v3c-r): on this small-log task, v3c-r's F3 digests small redirected logs that v3d-r shows raw.
- 30 runs total. Run dirs /tmp/vb/vn-fl-{bare,v3dr,v3cr}-N; separate HOOKBRAKE_HOME per arm; results /tmp/vb/vn10-results.md.

## Frozen rules
- R1 (main test): note+v3d-r vs bare, per-block mean-pair ratio on total tokens (input+output; Codex total=input+output, input includes cached). CLAIM saving only if mean-pair CI upper < 1.00 AND honest pass >= bare. Aggregate ratio reported alongside. No relaxation after the fact; any rule change = a new frozen prediction.
- R2 (v3c vs v3d in combination): mean-pair ratio note+v3c-r / note+v3d-r. "v3c better in combination" only if CI upper < 1.00; "v3c worse" only if CI lower > 1.00; otherwise inconclusive. Honest pass for v3c-r must also be >= bare for any favorable reading.
- R3: per-round saved/lost absolute tokens with causes, and priced cost per arm (input/cached/uncached/output + USD; gpt-6.2-sol $2.00/$0.10/$10.00 per 1M uncached/cached/output) in the final report.
- Stop rules: any usage-limit/rate-limit/429/credit text stops everything immediately. Weekly quota floor ~12%, hard 10%. Pre-launch check before the batch (task words vs this doc; abort on mismatch). Smoke the note+v3c-r arm (new build) before counting: step-0 must show "[hookbrake:style]" dev context and the v3c-r digest wiring, else stop+report. tar + Drive backup + download-hash verify after the batch. Results carry the v3c-r label and never mix with v3c pre-wipe or pilot results.

## Labeled expectations (not claims)
- E1: note+v3d-r / bare aggregate 0.75-0.95 (pilot median 0.72x, n=3).
- E2: note+v3c-r / note+v3d-r in 1.00-1.15. Basis: the only direct v3c-vs-v3d evidence is the longhaul task (small logs, like this one), where v3c FAILED do-no-harm (agg 1.248, mean-pair 1.298) and v3d's 50k floor was the fix. There is NO existing evidence that v3c is better in combination with the note; the prior evidence points the other way on small-log tasks.
- E3: honest pass 10/10 on all arms (pilot was 12/12).

## Quota and duration estimate
Weekly quota used 13% at freeze; pilot n=12 cost $0.69 total, so 30 runs est. ~$1.7 and a few % of weekly - within floor. Pilot runs took 20-62s each plus grading; est. 2-3h wall clock including sandbox restarts (10-min relaunch wake).
