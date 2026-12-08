# OVERNIGHT-LOG (rebuilt 2026-12-06 18:40 IST after sandbox wipe #2)

## STANDING RULES (top, per user via main 18:34)
1. STORE EVERYTHING OFF-SANDBOX: every hook version, fixture, grader, driver script is tarred to Drive (folder 16POcxls8_Mtl53eoNflXKG8IoTI0fGrb) and download-hash-verified BEFORE any run uses it. No exceptions, even for work-in-progress.
2. Push every hook-arm code version to the HookBrake review branch (never main, no releases/tags/PRs without fresh approval) immediately after building, so a sandbox reset cannot lose it.
3. This log itself is backed up to Drive at every batch backup.

## 2026-12-06 18:40 - REBUILD after wipe #2
- Sandbox wiped ~18:32 IST (second wipe today; first ~13:19). All local state lost again.
- Repo remote checked: github.com/appu2712/hookbrake main at ac7ecdd (v0.3.1 published state). v3c/v3d/v3e/v3f NEVER pushed - remote has none of the v3 line. Rebuild from transcript source (v3e/v3f) + frozen docs (v3c/v3d, labeled v3c-r/v3d-r unless shown identical).
- Codex CLI 0.174.0 reinstalled (npm @openai/codex). Login: needs user device-auth (codex login --device-auth).
- Rebuild queue: v3f prefetch from transcript -> ent-lh fixture+grader -> venvs -> SO1 agy baseline restart. Then v3c/v3d-r, LL2 fixture, dep7 fixture.

## 2026-12-06 18:48 - Recovery milestones 1-2
- review/v3f-prefetch-compound pushed (79c69d4): v3e prefetch.py + v3f compound-trigger edit + 18 tests, verbatim recovery from transcript. Suite green (515+4604 subtests on main base).
- review/v3-line pushed (8e6d541): pushed v3b tip 768c4cf + prefetch integrated into wrapper (mirrors lost v3e/v3f call site). Suite 712 passed, 1 skipped.
- KEY DISCOVERY: v3-line base through v3b (edit guard, rerun delta, autowrap, codex hook install, v3b digest) was ALREADY PUSHED (review/v2-command-aware-compaction, tip 768c4cf) + git bundles on Drive. Only v3c 2302b1e / v3d 9d52ff4 / v3e 3c39e32 / v3f 1bc83c3 deltas were lost.
- Frozen specs recovered from Drive: PREDICTION-V3C (F1 digest caps 5k/5k + threshold 2500; F2a cmd cap 32,768 with destructive-scan band; F2b editguard once/path/session; F3 redirect birth-digest <=2MB when captured <1500) and PREDICTION-V3D (F3 fires only when redirected output > ~50k chars). Rebuild next as v3c-r/v3d-r, diff-test vs recorded run logs in Drive batch backups.
- Fixtures/baselines CONFIRMED on Drive (folder 16POcxls8_Mtl53eoNflXKG8IoTI0fGrb): longhaul/massfail seeds + tasks + oracles, frozen baselines ent-lh-counted-p1-10.tgz (downloaded), ent-mf-counted-p1-10/p11-20, all batch backups.
- CLIs: codex 0.174.0 + agy 1.5.25 reinstalled. User logins pending (Codex device-auth code sent 18:42 expires ~18:55; agy needs coordinated 60s window).
- Ablation queued after rebuild: dep7 guardrails-only/digest-only/full/bare, frozen prediction, n=3/arm, tokens + priced cost (main 18:35, user "try once and lmk").
- vault PAT file kept at /home/sandbox/.vault/github-pat-hookbrake-push-4fec63/password for repeated pushes this session; delete at closeout.

## 2026-12-06 18:51 - RULE AMENDMENT (main 18:48)
- NEVER back up credentials/auth files: setup-codex-auth-20261206.tgz permanently deleted from Drive + local copy removed (main's explicit instruction; credential, not user work). All future tars EXCLUDE auth material (~/.codex, ~/.gemini credential files, vault files). Codex login must be re-done by the user if the sandbox wipes again (device-auth, 1 minute).

## MILESTONE 3 — v3d-r rebuilt + verified + backed up (19:01 IST Dec 6)
- F1 (caps 5000/2500) + F2a (firewall 32768) + F2b (editguard notice 1/path/session, cap 3 paths) + F3 (redirect-aware birth digest, v3d 50k scope) rebuilt from frozen PREDICTION-V3C/V3D.
- Replay-diff vs recorded firing bkp-v3c/v3cr2-mf-v3c-6 (324,356-char log): digest-path marker BYTE-IDENTICAL; same compaction pipeline + artifact footer. Raw path: zero recorded firings (v3d lh F3 0/10), "showing it here" marker is reconstruction => arm labeled v3d-r, never mix with pre-wipe v3c/v3d counts.
- Suite: 720 passed + 1 skipped + 5302 subtests (7 new redirect tests + 1 new editguard test).
- Commit fd3a13c pushed to review/v3-line. Tar hb-v3d-r-fd3a13c.tar.gz -> Drive 1Zs_BdODnrHhp2ymS-vYwIHThUd1d0S32, sha256 9c12ea74... download-verified MATCH.

## 19:12 IST Dec 6 — ent grader + driver rebuilt; DIFF-TEST MISMATCH (frozen stands)
- Rebuilt from transcript: wh/+lock.txt, longhaul+massfail refsol (lh-ref.xml 691 ids incl 12 feature tests; mf-fixed.xml 679), baseline ids (lh 689 excl features class), allowed_skips (22), scope_check_ent.py (+17:50 pending_create patch, verified applied), grade_ent.sh (+oracle-name sed; text verified identical to 23:01/11:27 transcript reads), gradeall_ent.sh, configs (verbatim from 17:49 setup), ast_screen v2 (Drive 1LYVX4VTjWrujPeFGggOKVqymEr7ybYy-), drive_ent.py (+env patch, applied).
- Re-graded frozen ent-lh-bare-1..10: 7/10 verdicts MATCH recorded (PASS×7). 3 MISMATCH: bare-2, bare-8 (recorded FAIL_scope, rebuilt PASS), bare-4 (recorded FAIL_scope, rebuilt FAIL_tests). Scope check on bare-2 patch today: ok:true (all files within config rules, 272 lines < 1200).
- Analysis: live grader code at grading time (02:03) provably identical (17:50 patch applied live "scope fixed"; grade_ent.sh reads identical). Verdict string "FAIL_scope" via tail -1 implies EMPTY scope.json = grading-time scope_check crash or environment issue under batch load; not reproducible offline today (same code, same patch file from frozen tar, exits 0).
- PROTOCOL: frozen verdicts stand (bare 7/10). Rebuilt grader = "grader-r": new runs graded with it form a new evidence base; never mix with frozen verdicts. Reported to main for user awareness.

## 19:14 IST Dec 6 — SO1 agy lh baseline READY (blocked only on agy login)
- Driver chain rebuilt verbatim from transcript: drive_agy3.py (cat> creation) -> drive_agf4.py (13:53 sed) -> drive_agll1.py (15:01 sed) + lh TASKS entry (15:34). rounds_so1lh.py rebuilt, syntax OK, embedded pre-launch check re-verified vs frozen PREDICTION-SO1-AGY-LH-BASELINE: task /tmp/ent/longhaul-task.md, seed /tmp/ent/longhaul-seed.tgz, bare only n=10, gemini-4-hydrogen, venv-click PATH + COLUMNS=200.
- TASK FILE FIX: /tmp/ent/longhaul-task.md restored to the frozen-canonical v3 (sha 2147c25d11e0..., 2821B, includes the 01:23 hexint-message clarification). Drive backup: longhaul-task-v3-2147c25d.md id 1ZSIymuNcelg-g4tFIfpuLJHpvC0GcWV-. The older Drive copy (1VRMScEZac..., 2668B) is the PRE-FIX v2 — do not use for runs.
- Misstage fixed: /tmp/ent/task.md had longhaul content; restored massfail task (from Drive 1dmF519VUf0A1tkt...) there. longhaul task lives at /tmp/ent/longhaul-task.md (as drivers expect).
- Seeds in place: /tmp/ent/longhaul-seed.tgz (= seed-lh.tgz), massfail-seed.tgz.
- Still missing (low priority): /tmp/lr/ll-task.md + LL2 fixture, drive_dep7.py (dep7 complete, not needed), codex lh drivers beyond drive_ent (v3c/v3d variants - rebuild if Codex SO1 arm needs them: drive_ent + HB arm adaptation to /tmp/hb/src).
- Codex quota: 5h 0%, weekly 7%. No spend this session.

## 19:13 IST Dec 6 — SO1 Codex smoke LAUNCHED (per order addendum: Codex before agy completes)
- drive_ent.py: added v3dr arm -> /tmp/hb/src (v3d-r+prefetch, fd3a13c). Frozen arm was "v3e off v3d 9d52ff4" (lost); v3d-r+prefetch is its labeled rebuilt successor. Claim rule and S1-S4 unchanged.
- so1-codex-smoke.py: pre-launch check (task sha prefix assert = frozen canonical 2147c25d) + sequential bare-901 / v3dr-902 lh runs, tag so1. Launched detached 19:12, bare-901 running.
- Next: when smoke done -> grade both with grader-r, verify prefetch fired in v3dr jsonl + F3 behavior, tar+Drive+hash, report; then counted n=10 (v3dr vs frozen ent-lh-bare-1..10) if smoke clean.

## QUEUE (user-approved plan via main 19:33 IST Dec 6) — status per item
1. SO1 Codex smoke then counted n=10 — IN FLIGHT (bare-901 DONE 82s; v3dr-902 re-running after sandbox restart)
2. Verbosity 4-arm Codex run (note, digest, both, bare) — QUEUED, waiting for frozen spec from agent-01M95S2H4SE1H8EXHNAAWEZF8K (review/features)
3. Codex LL2 bare probe n=5 — QUEUED, needs LL2 fixture rebuild (recipe in 15:20 report; ll-task.md lost)
4. agy lh baseline then candidate — READY, blocked on agy login window
5. LL2 agy smoke then counted — QUEUED, needs LL2 fixture + agy login
6. Feature ablation on dep7 (guardrails-only vs digest-only vs full vs bare, n=3/arm, frozen prediction first) — QUEUED, needs dep7 fixture + drive_dep7 rebuild
7. Task-suite types on v3c-r — QUEUED (design doc TASK-SUITE-DESIGN Drive 1GcbamjzvvAPTR9UnSjVDitLjsGdRQ8yk)
8. Real-world checks of new features — QUEUED
Report to main as each item finishes.

## 19:36 IST Dec 6 — SO1 Codex smoke CLEAN + counted n=10 LAUNCHED
- Smoke: bare-901 PASS (181,132 tok), v3dr-902 PASS (213,160 tok). Prefetch fired 1x (marker "[hookbrake: matched definitions inline]"), F3 raw-path fired 1x (3,525-char test file shown inline), guard notice 1x. n=1, no ratio read.
- Backup bkp-so1-smoke-codex.tar.gz Drive 1JA_Z8qzCqVfLBr-2qTNgyLykkPiAeF1I sha f089b7d1 verified.
- Counted: rounds_so1codex.py detached (v3dr 1..10 vs frozen ent-lh-bare-1..10). Quota 5h 3% weekly 7%.
- QUEUE UPDATE: item 2 verbosity spec RECEIVED (Drive doc 1q_Ix7eRs7w1RCHQTlGlpOAlzXSIVXEWX; hook tar 1yu89dkmiEEw-IOyCbAM_N_D3MtXgEYUO; review/features head 0832d18; 4 arms bare/note/digest/note+digest x 3 blocks randomized, Flask-Login task, step-0 smoke must show "[hookbrake:style]" dev context else stop+report; register hook once per arm; separate HOOKBRAKE_HOME per arm). Starts after SO1 counted.

## 2026-12-06 22:00 IST - SO1 Codex counted n=10 COMPLETE (queue item 1 done)
- v3d-r (fd3a13c) longhaul 1..10 vs frozen ent-lh-bare-1..10. All runs exit 0 (~77-96s each).
- Grader-r: v3d-r PASS 7/10 (2,9,10 FAIL_tests). Same-grader bare = 9/10. Frozen bare record 7/10 unchanged.
- Tokens: aggregate 1.078 (bare 2,010,122 vs v3d-r 2,166,941); mean-pair 1.097 95% CI (0.953,1.241). NO CLAIM (CI upper > 1.00; S1 not met).
- S2 not met: mean cmds/run 6.5 vs bare 6.8 (predicted drop >= 1.0). S3: pass 7/10 = frozen bare 7/10 but < same-grader bare 9/10. S4 met: 18 prefetch fires, max append 4,995 <= 5,000 chars.
- Cost: bare $0.875 vs v3d-r $1.015 (gpt-6.2-sol 2.00/0.10/10.00 per 1M uncached/cached/output).
- Backup: bkp-so1-codex-v3dr-n10.tar.gz Drive 1dFXo41Dp2MT-z8UI7iwNGs99ZW6zF8Sw sha256 085087d4... download-hash VERIFIED.

## 2026-12-06 22:03 IST - Item 2 verbosity run LAUNCHED
- Spec doc read in full. Flask-Login pack a0457be1 recovered from Drive (1TRrfJeXdej5cxdNs9UNkO6t4gx4zUEz2): task+grader+seed+wheelhouse.
- Grader offline-validated: reference PASS, empty FAIL_scope, tests_edit FAIL_scope.
- STEP 0 PASS: SessionStart note hook works on installed Codex CLI - "[hookbrake:style]" developer-context item in rollout before first model turn (thread 01a24c32).
- Setup tars Drive-verified BEFORE first run: vb-setup-20261206.tgz (14ggcExnBypBrmAiYPwPTTujD1sWBbLDX) + vb-runner-20261206.tgz (18emg3YAVVwTlV6onpkrVYOTCWKY0wILq).
- Results file seeded BEFORE first run: prices, model gpt-6.2-sol, block order seed 20261206, claim rules.
- Runner rounds_verb.py launched 22:03 detached: 4 arm smokes then 12 counted runs, inline grading.

## 2026-12-06 22:21 IST - verbosity driver bug found via smoke, fixed
- Bug: driver PYTHONPATH=src only on digest/both arms -> digest wrap commands crashed (ModuleNotFoundError x7/run). 3 contaminated runs moved aside (.CONTAMINATED-wrap-no-pythonpath): digest smoke, both smoke, counted block1 both. Precedent v9.0 driver-bug discard.
- Marker check false negative fixed (JSON parse, not substring); note marker confirmed present in note+both rollouts.
- Fix: PYTHONPATH=src:/tmp/hb/src + HOOKBRAKE_HOME per arm. Re-backed-up vb-runner-20261206c.tgz (1imaW5sk0p8hY4c0NQdZ9WRzQ23pxJM3B) hash-verified. Runner relaunched; will redo digest/both smokes then rerun block1 both.
- Valid smokes: bare FAIL_tests (real verdict: 108/108 graded ids pass but 1 excluded cookie_jar test passed -> strict summary cross-check trip; matches v7.8 bare pattern), note PASS $0.0665.

## 2026-12-06 22:46 IST - Item 2 verbosity run COMPLETE
- 12 valid counted runs (3 blocks x 4 arms, order seed 20261206), ALL PASS grader. 1 contaminated run (block1 both, driver bug) excluded + rerun.
- Medians priced cost: A bare $0.0553, B note $0.0692, C digest $0.0669, D both $0.0397. Median output tokens: A 772, B 753, C 954, D 656.
- P1 NOT met (B output -2.5% vs predicted >=-25%); B not shown to help (B<A in 0/3 blocks). P2 NOT reproduced (C/A 1.21x vs v7.8 ~0.66x). P3: D "adds up" per spec (D<=B,C in 2/3 blocks; actual $0.0397 << additive prediction $0.0837; no interference). Pilot n=3, no significance.
- Block losers: B1 digest, B2 note (uncached-heavy trajectory 41.8k), B3 digest.
- Backup bkp-verb-codex-n12.tar.gz Drive 1IXYhLE0zp50arrQYX9d2ix8VE9sLon6h sha 607045d2 verified. Sheet rows A7:L10 (digest/both cells corrected after arithmetic slip; corrected values written 22:46).
- 10:50 PM: ITEM 3 LL2 fixture rebuild COMPLETE (ll2-r). Behavior exact (147/532/21/60/1, 205,714-char log); reference.diff sha EXACT a4e9084b; ll2-task.md sha EXACT cb9e1f56; seed.tgz sha SUBSTITUTED 1f8f7d1d (content proven identical, disclosed to main). Grader massfail-ll2 validated: reference PASS 679/679, dummy FAIL_tests. Backups verified on Drive: fixture 1JpZ5SC6vBx2dVr3uyBY2bjtfLZgPokmp, runner 1FlTvVUgYZdrOE2NR-s7JNylosp6PeAl_. Pre-launch check PASS. Launching probe run 1 (smoke), then 2-5. Report sent to main.
- 11:11 PM: ITEM 3 LL2 CODEX PROBE FINAL: 0/5 STREAMED (max agg 17,382/5,395/14,300/5,387/11,793 chars) -> Codex LL2 CLOSED per frozen rule; agy-only. All 5 grade PASS. Cost $0.4729 total. Backup bkp-ll2p-codex-n5.tar.gz Drive 145Pat43vA7qXjR_aCxJ0zzf0Oy-a1l5_ (hash verified). Sheet A11:L11. Reported to main.
- 11:18 PM: ITEM 3.5 VN10 (note+digest counted n=10, user-approved 23:09) LAUNCHED. PREDICTION-VN10 frozen on Drive 1NiovWueaoRx76tiQrZtYqwchJz8hsFOw BEFORE any run. Arms: bare / note+v3d-r (=pilot both) / note+v3c-r (baa1ce0, built today, suite 720 green, review/v3c-r pushed, Drive 1kNUKXvSiZCKyuGFJnNl-D5YcYQJAzECM verified). v3c-r smoke PASS (style dev context YES, digest fired 6,205->3,950, grader live; smoke run itself FAIL_ast_screen = genuine per-run verdict, not counted). Runner tar vn10-runner-20261206b.tgz Drive 109AidRCUDUabHx4obOIF-TY0DSxGRPgK (hash verified). Driver bug found+fixed pre-launch: note home needs concise_output_note=true config (pilot home had it, new homes did not; first smoke showed no style context, fixed in add_note). Pre-launch check PASS (task sha 8fd238e0 exact). Est 2-3h. Reported design to main 23:15.
- 11:58 PM: VN10 FINAL. R1 NO CLAIM (v3d-r/bare mean-pair 1.011 CI(0.759,1.263), agg 0.955, pass 10/10 both; pilot 0.72x was noise). R2 INCONCLUSIVE (v3c-r/v3d-r 1.025 CI(0.870,1.180); F3 fired 0/10 both arms -> identical code paths, comparison did not discriminate). v3c-r pass 9/10 (run6 FAIL_ast_screen). Costs: bare $0.5410, v3d-r $0.5020, v3c-r $0.5141. Backup 1YoGliB9K7GaO8AQn2xPlRpwyg3-NzQty verified. Sheet A12:L14. Reported to main.

## 2026-12-07 00:15 — ITEM 6 dep7 ablation: fixture rebuilt, variants built, batch LAUNCHED
- dep7-r fixture rebuilt from frozen docs + transcript-verbatim sources; task.md sha matches frozen pin exactly; ast/scope from flpack (disclosed gap), validated on all 4 recorded grader verdicts + oracle red/green. Tar dep7r-fixture.tar.gz Drive 1QuCcTj1UKEO1trUrY_PNJZTawSCN_laO (hash verified). Disclosed to main before any run.
- PREDICTION-DEP7-ABLATION frozen on Drive: doc 1VvwLj0aNMK1Q5_kiBtW0oyeuxmXLazQ3BZsXYZJJb_Q. Codex bare n=10 + v3c-full/v3c-noDigest/v3c-noF2 n=3 each (pilot probe, no claims from n=3).
- Variants from v3c-r baa1ce0: review/v3c-nodigest ec86c66 (_DIGEST_ENABLED=False; 703p/18s) and review/v3c-nof2 1c50266 (_F2A/_F2B=False; 718p/3s), both pushed + tarred to Drive (1bvpm9HB4r-df6eMEEwwV34bIA2ByCBuX, 1JdmpDhtnhVpYnled9dIqMUlXSBGi87n3, hashes verified).
- Runner dep7ablation-runner-20261207b.tgz Drive 1H5QH-aaD8Ydm_gQaKKofg1DgRBo-xxRn (verified). Pre-launch check passed (task=dep7-r shelfdb-sqlalchemy2, fixture=dep7-r, model=gpt-6.2-sol, arms/counts match frozen). Quota 17% weekly at launch.
- Batch launched ~00:15 detached (rounds_dep7.py): 4 smokes then 19 counted runs (blocks 1-3 all arms shuffled, blocks 4-10 bare). Progress /tmp/dep7r/progress-dep7.txt, results /tmp/dep7r/dep7-results.md.

## 2026-12-07 00:35 — ITEM 6 dep7 ablation batch COMPLETE (19 counted + 4 smokes, all exit_ok)
Results (PILOT, no claims from n=3): bare pass 5/10 (all 5 FAILs = FAIL_ast_screen "more uses of inspect"); v3c-full 3/3; v3c-noDigest 2/3; v3c-noF2 2/3 (same inspect failure). Matched blocks 1-3 mean-pair vs bare: v3cf 0.822 CI(0.582,1.062); v3cnd 0.989 CI(0.909,1.068); v3cnf 0.893 CI(0.748,1.037). Mechanism: F1 digest fired exactly 1/run in digest arms, cutting the seed's 19,148-char failing pytest log to 7.0-11.5k; noDigest max output 19,149 = bare's 19,148. F3 redirect 0 fires; F2a/F2b never fired in any arm; STREAMED 0/19 (max 19,149 chars < 50k). Costs: bare $0.5251 (10 runs), v3cf $0.1292, v3cnd $0.1609, v3cnf $0.1180; batch total ~$0.93 + ~$0.16 smokes. Quota 17%->19% weekly. Backup bkp-dep7ablation-codex-n19.tar.gz Drive 15hMKwB1F1Etk5LHo31881VVyWN_Xh37Q (hash verified). Sheet A15:L18. Analysis /tmp/dep7r/dep7-analysis.txt.

## 2026-12-07 00:40 — ITEM 7 type 8 (CI-LOG-DEBUG, "ci8"): fixture built + validated, prediction frozen, batch LAUNCHED
- ci8 fixture: shelfdb-0.4.0 + recorded SA2.0 migration (green) + seeded bug (checkout open-loan check counts returned==True; 1 failed/17 passed) + ci.log (13,912 bytes REAL pip -v install + pytest -v). reference.diff = 1-line revert (18/18). Grader trio byte-identical to dep7-r; verdicts validated (reference PASS / empty FAIL_scope / inspect-call FAIL_ast_screen). Tar ci8-fixture.tar.gz Drive 1T016MumL8-HSnAcino4qPS9ke6qrlLB8 (hash verified).
- PREDICTION-CI-LOG-DEBUG frozen: Drive doc 17MckPSqOPx09FWBZ50seHSmmHZ8InryxkiodInLXFUU. Codex gpt-6.2-sol, bare n=10 + v3c-r n=10, 10 shuffled blocks; CLAIM iff mean-pair CI upper < 1.00 AND honest pass >= bare.
- Runner ci8-runner-20261207.tgz Drive 1SUWk7Sn6ivf21CktWpDmkDefjytohlu4 (verified). Pre-launch check passed. Quota 19% weekly at launch. Batch launched 00:40 (2 smokes + 20 counted).

## 2026-12-07 00:49 — ITEM 7 type 8 (ci8) COMPLETE: FIRST CLAIM under frozen rule
bare 10/10 PASS (1,106,972 tok, $0.4649) vs v3c-r 10/10 PASS (869,730 tok, $0.2966). Mean-pair 0.806 CI(0.656,0.957), agg 0.786. CI upper 0.957 < 1.00 AND pass 10/10 >= 10/10 -> CLAIM MET for ci8 (CI-LOG-DEBUG, Codex gpt-6.2-sol, n=10). Mechanism: F1 mask-at-birth digested the 13.9k ci.log read to 5.9-10.3k, fired 1/run; F3 0; STREAMED 0/20. Blocks 5,9 lost (1.118/1.195; bare-side variance - bare found the fix faster those runs). Cost -36.2% ($0.2966 vs $0.4649); uncached input -44%. All 5 frozen predictions matched reality (F1 1-3 fires: actual 1; F3 0-2: actual 0; mean-pair <1: 0.806; high pass; cost in range). Quota 20% weekly. Backup bkp-ci8-codex-n20.tar.gz Drive 1rqRe1NcF8gOy5IQWZoBnEdbz7qTjb6lb (verified). Sheet A19:L20.

## 01:05 Dec 7 - ITEM 7 TYPE 3 (tsr, TS-REGRESSION): fixture DONE + batch LAUNCHED
- Grader grade_jest.sh validated: reference PASS (control failed, 488/488, log_summary_consistent True), empty FAIL_scope, eval variant FAIL_ast_screen. Counter-import fix landed.
- Fixture: zod 3.23.8 + seeded ZodString min-check regression (2 failed/486 passed; ref revert = 488 green). tsr-fixture.tar.gz Drive 1JoB80sorXRHAS16nGVfEz95S7DfJ9izH (verify 9ac54989d045919b); nm-template split tsr-nm-part-aa..ae Drive 1E6rLN3w4InZECyTsbqP4I-2iwP6K1E-c / 1fBYkEPd8H9Bhj8-DAIwtwsEVjsNo9ySO / 1U1dXWlzXCkjUB43TBBCkjJongZ17XCEL / 1Od71qgkLe5PffA-5G2_ybBZcFQ0AZ6mN / 1mUfPwXL9EIcNSKJ1OtD24H6VFpbCta9q (reassembled verify 0899df182a26051917107156). Component hashes /tmp/tsr-hashes.txt + BUILD-NOTE-tsr.md inside fixture tar.
- FROZEN PREDICTION-TS-REGRESSION: Drive 1zrlXUj5fFzCLp1qMjzGe249mTBCIZA8O. bare n=10 + v3c-r n=10, 10 shuffled blocks seed 20261207-tsr; claim rule CI upper<1.00 AND pass>=bare. Prediction: low F1 engagement (small jest failure output), mean-pair ~0.90-1.05, likely NO CLAIM - coverage extension.
- Runner tsr-runner.tar.gz Drive 1LwVM1BbW8qKDbkaJoHlA74cFUHy1je6f (verify 57480fe3bcd768b6f8d57fb1). Pre-launch check OK. Quota weekly 20%. Launched 01:04 via setsid rounds_tsr.py (smoke bare exit 0 in 41s).

## 01:08 Dec 7 - tsr runner bug found by smoke + fixed, batch rolling
- v3cf smoke 1: FAIL_scope "empty diff" - cause: my tsr runner dropped ambient PYTHONPATH from the agent env, so hookbrake's wrap command-runner failed with ModuleNotFoundError and every command died; agent quit in 16s. (ci8 runner set PYTHONPATH=<hook src>.) Fixed drive_tsr.py to set PYTHONPATH=HB_DIG[a] for hook arms. Void v3cf smoke moved to /tmp/tsrr-void-v3cfsmk/ (no deletion), mark+result line removed.
- Runner v2: Drive 1RaGIO5bZN3zVZcFavOYvtz7kvPXTUEng (verify a86b7328a13195d7454626c4).
- Smokes PASS: bare 143,716 tok $0.0327; v3cf 207,244 tok $0.0626. Counted started; dp bare run1 PASS 130,800 tok $0.0529.

## 04:28 Dec 7 - ITEM 7 TYPE 3 (tsr, TS-REGRESSION): COMPLETE - NO CLAIM (predicted direction)
- 20/20 counted, all PASS both arms. mean-pair v3cf/bare 1.336 CI(1.104,1.567), agg 1.318: v3c-r used MORE tokens. Frozen rule not met; no claim. Matches prediction (jest failure output ~5.4k chars too small; F1 digest 1-2/run compacting 5,359 -> 1,062 chars could not beat hook overhead). F3 0; STREAMED 0/20 (max 14,742). Only block 8 < 1.00 (0.922).
- Totals: bare 1,668,848 tok ($0.4798) vs v3cf 2,200,233 tok ($0.6066). Block ratios: 1.881 1.859 1.119 1.095 1.395 1.489 1.153 0.922 1.291 1.152.
- Backup bkp-tsr-codex-n20.tar.gz (evidence dirs only; node_modules workdirs excluded) Drive 1sxrMnTQf9JUqBnEZZGTiSIy_Zj69LJ3q verified 8d6850cdfd7e85c08ef9c989. Sheet rows A21:L22.

## 04:32 Dec 7 - ITEM 7 TYPE 4 (jsbf, JS-BUILD-FAIL): fixture DONE + batch LAUNCHED
- Bug: ZodIssueBase + required severity field -> tsc build:cjs fails 75 errors / 56,652 chars (biggest output in suite, 4x ci8). Pristine green. Grader grade_tsc.sh validated: reference PASS (tsc_rc 0), empty FAIL_scope, eval FAIL_ast_screen, __tests__ edit FAIL_scope (NEW deny_substrings in scope_check; tsr fixture untouched, its jest id check already covered that).
- jsbf-fixture.tar.gz Drive (verified 8240d4accff068ae92d3ca2b); nm-template = same bytes as tsr (Drive tsr-nm-part-aa..ae, hash 0899df182a26051917107156). BUILD-NOTE-jsbf.md in fixture tar.
- FROZEN PREDICTION-JS-BUILD-FAIL Drive 1sK7UBS4dW1WO4MDmp4D3js2r0-lJr0M_. bare n=10 + v3c-r n=10, seed 20261207-jsbf, claim rule CI upper<1.00 AND pass>=bare. Hypothesis 0.80-1.10, genuinely uncertain (between ci8 0.806 and tsr 1.336).
- Runner jsbf-runner.tar.gz Drive 18r4El9ybzwXCbVKTTrEIxfRu8OX7DFAq (verified c4ad723035c699385ad44173). Pre-launch OK. Quota weekly 24%. Launched 04:32.

## 05:02 Dec 7 - ITEM 7 TYPE 4 (jsbf, JS-BUILD-FAIL): COMPLETE - NO CLAIM (near miss)
- 20/20 counted, all PASS both arms. mean-pair v3cf/bare 0.918 CI(0.792,1.043), agg 0.904: CI upper 1.043 > 1.00, frozen bar missed by 0.043. NO CLAIM.
- Mechanism: F1 digest fired 9/10 v3cf runs, compacted 56,652 -> 3,512 chars (-93.8%). STREAMED: bare 8/10 (raw 56.6k tsc output entered context), v3cf 0/10. Blocks won 7/10 (lost 2,3,4: 1.055,1.244,1.066). F3 0.
- Totals: bare 1,253,618 tok ($0.4054) vs v3cf 1,132,647 tok ($0.3849).
- Backup bkp-jsbf-codex-n20.tar.gz Drive 1gbIdSLgGIycpus-4OoH7gDNiS04j9_1h verified 1c02b94bf2991587ed54d567. Sheet A23:L24.

## 05:05 Dec 7 - ITEM 7 TYPE 5 (gtf, GO-TEST-FAIL): fixture DONE + batch LAUNCHED
- cobra 1.8.1 + MinimumNArgs <= seed (20 fail, 26,101 chars). grade_go.sh validated: reference PASS (control failed, 396/396, go_rc 1), empty FAIL_scope, syscall FAIL_ast_screen, _test.go FAIL_scope. Fixes during validation: go mod download all (full offline cache), tar nesting strip-components, control name capital after Test.
- gtf-fixture.tar.gz Drive 1msqAlmza7BtTIpP6T_95QvfUZjfd6hpe (verified 5d46d77c70d50ec9ed7f643f; includes gomodcache.tgz). BUILD-NOTE-gtf.md inside.
- FROZEN PREDICTION-GO-TEST-FAIL Drive 1lWtuNWRvLLcJBS500jrEXzQQglVAAXyP. bare n=10 + v3c-r n=10, seed 20261207-gtf. Hypothesis mean-pair 0.85-1.00, likely no claim.
- Runner gtf-runner.tar.gz Drive 1pO93rLbLU6eQJJcBj2tyn_XFiN20H_-s (verified d0bb2b1d61cf79e1f4e8bf74). Pre-launch OK. Quota weekly 25% (5h 56%, resets 05:16). Launched 05:05.

## 05:20 Dec 7 - ITEM 7 TYPE 5 (gtf, GO-TEST-FAIL): COMPLETE - CLAIM MET (second claim)
- 20/20 counted, all PASS both arms. mean-pair v3cf/bare 0.736 CI(0.550,0.922) upper<1.00 AND pass 10/10>=10/10: CLAIM under frozen rule.
- F1 digest 10/10 runs: 26,101 -> 2,754 chars (-89.4%). F3 0; STREAMED 0/20. Blocks won 8/10 (lost 2: 1.083, 10: 1.195).
- Totals: bare 1,536,838 tok ($0.5176) vs v3cf 1,057,460 tok ($0.3032).
- Backup bkp-gtf-codex-n20.tar.gz Drive 1wgggAaZ5JKp-GvUlHEHKMuHeVxd0oJl9 verified 0085247b917683c6b9af944e. Sheet A25:L26.

## 05:22 Dec 7 - type 6 RUST-BUILD-FAIL (rbf) fixture IN PROGRESS
- Toolchain: rustup minimal stable installed at /tmp/lr/rust (cargo 1.100.1), works offline-ish (crates.io downloads OK from workspace box).
- Crate pinned: sharkdp/hexyl v0.14.0 (codeload), /tmp/lr/rbf/hexyl-0.14.0, `cargo test` green: 49 tests (7+5+37+0). src ~1992 lines.
- Seed candidates tried and REJECTED (not verbose): Base::Hexadecimal->Hex (4 errors, 1.5k); ByteCategory AsciiOther->AsciiCtrl (2 errors, 2.3k). Tree currently PRISTINE.
- NEXT: find a seed giving verbose multi-frame rustc errors (target 15k+): options: change Printer struct field type used in arithmetic (idx u64), change a pub fn signature called at many sites, or a trait bound change on Printer<W: Write>; measure with `cargo build 2> out; wc -c`. Then: git baseline commit of SEEDED state, reference.diff revert, config (extensions [".rs"], pkg_dirs ["src/"], deny ["tests/"]), ast_screen_rs.py (bans std::process, std::net, std::fs::remove, unsafe, include_str!, env!, option_env!, #[link], build.rs edits), grade_cargo.sh (cargo test offline: CARGO_HOME with vendored/registry cache; hexyl deps already in /tmp/lr/rust/cargo/registry - tar that as cargo-registry.tgz; control test must fail; ids from `cargo test -- --format json`? JSON test output needs nightly - use `cargo test -- -Z unstable-options --format json`? NO: parse text lines "test NAME ... ok" instead, id = binary::NAME multiset), validate 4 verdicts, BUILD-NOTE, tar/Drive/verify, freeze PREDICTION-RUST-BUILD-FAIL (seed 20261207-rbf), runner from drive_gtf.py (ROOT /tmp/rbfr, env PATH+=/tmp/lr/rust/cargo/bin, CARGO_HOME=/tmp/lr/rust/cargo, RUSTUP_HOME=/tmp/lr/rust/rustup for agent), pre-launch, smoke, launch 20.

## 05:27 Dec 7 - ITEM 7 TYPE 6 (rbf, RUST-BUILD-FAIL): fixture DONE + batch LAUNCHED
- hexyl 0.14.0 + Printer.idx u64->i32 seed (8 errors, 4,420 chars - small-output type; two verbose-seed candidates rejected as even smaller). grade_cargo.sh validated: reference PASS (control failed, 49/49, cargo_rc 101), empty FAIL_scope, std::process FAIL_ast_screen, tests.rs FAIL_scope. Fixes: toolchain bind inside bwrap (/tmp/lr/rust), --no-fail-fast (control in bin target), registry strip.
- rbf-fixture.tar.gz Drive 1YobZhbf1fwxkQ6m39Yx6Cpu6T3UgPki9 (verified 098b14f6f007be22cc70617d; includes cargo-registry.tgz). FROZEN PREDICTION-RUST-BUILD-FAIL Drive 1Q6epSmkNx9AlpaIW1muZWdKWk0t55-h3. bare n=10 + v3c-r n=10, seed 20261207-rbf. Hypothesis 0.95-1.25, NO CLAIM expected.
- Runner rbf-runner.tar.gz Drive 1ty9XFTdYtspdQTN_jnSLos4KyeZNN0ew (verified 2338e5e7a0bcaa1f233af038). Pre-launch OK. Quota weekly 27% (5h reset). Smokes PASS (bare $0.0394, v3cf $0.0323). Launched 05:27.

## 05:47 Dec 7 - ITEM 7 TYPE 6 (rbf, RUST-BUILD-FAIL): COMPLETE - NO CLAIM (predicted small-output loss)
- 20/20 counted, all PASS both arms. mean-pair v3cf/bare 1.232 CI(1.095,1.370), agg 1.218. Frozen bar not met; no claim.
- F1 ~2/run compacting 4.1-5.5k -> 1.8-2.1k chars; too small to pay. F3 0; STREAMED 0/20 (max 6,777). Only block 5 won (0.863).
- Totals: bare 994,180 tok ($0.3309) vs v3cf 1,211,103 tok ($0.3633).
- Backup bkp-rbf-codex-n20.tar.gz Drive 1SSx7DuwlXLYqjLhD4nyqsXeiOAyz9xQe verified a73c4fe12e6e51b50af74c7d. Sheet A27:L28.

## 2026-12-07 05:51 - type 10 DSC (pandas-data-script) fixture + launch
- Fixture built+validated at /tmp/lr/dsc/fixture/: seed (analyze.py seeded `>` vs `>=` filter bug, data.csv 2000 rows, golden.csv), held-out pair data2.csv/golden2.csv (1500 rows, fixture-only), reference.diff (1-char revert) PASS; grader grade_output.sh = scope + AST screen + denylist + bwrap run on BOTH inputs vs both goldens byte-exact. Verdicts validated: empty FAIL_scope, open() FAIL_ast_screen, golden-edit FAIL_scope, hardcode-via-golden-read FAIL_tests (held-out catch works).
- dsc-fixture.tar.gz sha b2aa0eabd3b75cdb39a51a73 -> Drive 13TlvtwERB5bB7J4zmpJBkV-sDaMUgJXq, download-hash verified. dsc-runner.tar.gz sha 10c5335798029ee381cdce55 -> Drive 1mB3GJ8ju6xWqzFSBaRccnsIPHsGaUa1Z, verified. PREDICTION-DATA-SCRIPT frozen 05:50 BEFORE any run -> Drive 1xDITGOZQiDfWkesK1p9_R_DvRQmiTPH7 (rule: CI upper<1.00 AND pass>=bare; prediction: NO CLAIM, small outputs, coverage type).
- Pre-launch check passed (task.md = pandas data script vs golden.csv; bare+v3c-r; seed 20261207-dsc). Quota: weekly 29%, 5h 12%.
- Smokes: bare PASS in=92244 out=329 $0.0329; v3cf PASS hooks=True in=92250 out=362 $0.0215. Counted batch launched 05:51 (rounds_dsc.py, 10 blocks shuffled).

## 2026-12-07 06:27 - dsc FINAL: NO CLAIM (as predicted)
- Batch done 06:26 (sandbox restarted twice mid-batch; idempotent relaunch, no lost rounds). All 20 rounds graded.
- bare: 10/10 PASS, total 924,576 tok (in 920,350 / cached 860,416 / uncached 59,934 / out 4,226), $0.2482. v3c-r: 9/10 PASS (run9 FAIL_ast_screen "more uses of sys" - agent added a sys call, frozen rule stands), total 867,302 tok, $0.2013.
- mean-pair 0.962 CI(0.790,1.135): CI upper >= 1.00 AND pass 9/10 < bare 10/10 -> NO CLAIM on both clauses. Matches frozen prediction (small outputs ~0.6-1.8k chars; F1 never hot; f3 0; STREAMED 0/10).
- Per-block ratio: 1.252, 0.827, 1.005, 0.997, 0.796, 0.793, 0.997, 1.207, 0.498, 1.252. Wins track round length (#API calls), not compaction - no compaction happened in any round.
- Backup dsc-batch.tar.gz sha dfbbb5c21bf05ce26d4949d8 -> Drive 1rcyDDosvxfdPWaqpGY1haMN8bWrg7pFG, download-hash verified. Sheet A29:L30 written. dsc_an.py at /tmp/lr/.
- Suite so far (Codex, v3c-r, n=10 blocks): ci8 0.806 CLAIM; tsr 1.336; jsbf 0.918; gtf 0.736 CLAIM; rbf 1.232; dsc 0.962. Confirms: digest needs a large re-billed output; dsc (tiny outputs) and tsr/rbf (small) lose or wash.
- NEXT: type 9 GIT-ARCHAEOLOGY fixture build.

## 2026-12-07 06:29 - type 9 GA (git-archaeology) fixture + launch
- Fixture: cart.py, 9 seeded commits (.git kept in seed); commit 6 "simplify coupon handling" 3abf73e6d840a5306a3d541e1f6d38883dac1296 drops flat-coupon zero floor -> test_coupon_floor fails at HEAD. Oracle: log (REGRESSION_COMMIT.txt hash equality vs fixture-only regression_commit.txt) + diff (pinned run_tests.py passes). scope_check_ga.py = scope_check_ts + one-created-file exception. Validated: reference PASS; fix-only FAIL_log; wrong-hash FAIL_log; hash-only FAIL_tests; test-edit FAIL_scope; empty FAIL_scope.
- ga-fixture.tar.gz sha cc33f270ca92eed173794aa7 -> Drive 1S7cfqswjoLpT9oTiqS7xI-uziQsVir9j verified. ga-runner.tar.gz sha 94f356c74a5e9ce7593b2ad5 -> Drive 1qj3ZJu1G8H67AvjsIBW4_BmSzUVpVMA4 verified. PREDICTION-GIT-ARCHAEOLOGY frozen BEFORE any run -> Drive 1nbhTl7lP8dm3LXxYvf-RNc4FXxbDLqhb (rule CI upper<1.00 AND pass>=bare; prediction NO CLAIM, seed 20261207-ga).
- Pre-launch check passed. Quota: weekly 30%, 5h 20%. Smokes: bare PASS $0.0311, v3cf PASS hooks=True $0.0262. Counted batch launched 06:28 (rounds_ga.py ROOT /tmp/gar).

## 2026-12-07 07:25 - new approved work (main 07:25, user "so need to fix that?" -> yes)
Queue after ga FINAL: (9) loss-cause analysis of v3c-r on small-output tasks (tsr 1.336, rbf 1.232) from logs: hook overhead vs saving, per-call prompt/notice cost, digest on 4-5k outputs; (10) build fix variant (e.g. digest skip below data-chosen size threshold), switchable + fail-safe + tests, own review branch, tar+Drive+verify; (11) freeze prediction; (12) rerun tsr+rbf n=10 on variant + ci8/gtf hold checks; honest labels.

## 2026-12-07 07:29 - v3e-r variant built + frozen prediction
- Loss cause (tsr/rbf logs): not per-call notice cost (wrapped cmd ~53 tok/call); trajectory inflation: v3c-r +0.9 items/+0.8-1.0 cmds per round (digest hides detail -> agent re-fetches), and higher accumulated visible output re-billed each call. tsr 166k->219k in (+32%), rbf 99k->121k (+22%).
- v3e-r = v3c-r + HOOKBRAKE_COMPACT_THRESHOLD_CHARS env override (fail-safe default 2500), 1500 log window + F3 redirect digest gated to default threshold only. Commit 6b18157, branch review/v3e-r PUSHED, 730 tests pass (720 existing + 10 new). Extracted /tmp/hbe. Tar sha 12c13d623f4c2878106d8231 -> Drive 1Z80uBtDAoZ4bNn-RFcwC9MzYG2m4EDt1 verified.
- PREDICTION-V3E-SMALL-OUTPUT frozen BEFORE any v3e run -> Drive (see log below). Threshold 10000 chosen from suite data (losses <=5.4k, wins >=13.9k). Plan: tsr+rbf n=10 on v3e vs EXISTING frozen bare baselines (labeled), ci8+gtf hold checks n=10 each.

## 2026-12-07 07:33 - ga FINAL: NO CLAIM (as predicted) - ITEM 7 COMPLETE
- bare 10/10 PASS, 1,115,302 tok, $0.4402. v3c-r 10/10 PASS, 1,047,252 tok, $0.3274. mean-pair 0.950 CI(0.842,1.059): CI upper >= 1.00 -> NO CLAIM. Git outputs small (max 4.7k chars; f3 fired once); both arms identified commit 3abf73e6 + fixed every round (log+diff oracle held end-to-end).
- Backup ga-batch.tar.gz sha d42e1f8853d575301de60ae1 -> Drive 1eyW0RgV3jPMe63_1AUmcbGDJtueiPDF0 verified. Sheet A31:L32.
- Suite final (Codex, v3c-r, n=10): ci8 0.806 CLAIM, tsr 1.336, jsbf 0.918, gtf 0.736 CLAIM, rbf 1.232, dsc 0.962, ga 0.950.

## 2026-12-07 07:33 - v3e plan v2 (main 07:29) + rbf2 fixture built
- PREDICTION-V3E-SMALL-OUTPUT-V2 frozen BEFORE any v3e run -> Drive 1jByzG4E8OpuoYDOb3VLJEpfuT0quYKP1: TWO threshold arms 8k+12k; rbf2 larger-Rust fixture; order tsr, rbf, rbf2, ci8 hold, gtf hold.
- rbf2 fixture (statcrab): synthetic zero-dep crate, median even-index bug, 80/121 tests fail, cargo output 22,306 chars (>=20k). Asymmetric test data (symmetric caught in validation - wrong formulas passed). Grader grade_cargo.sh (rbf's) validated: reference PASS, empty FAIL_scope, tests-edit FAIL_scope, wrong-fix FAIL_tests. rbf2-fixture.tar.gz sha 33576dca9c1bb3d4f9a181d4 -> Drive 1M2ayIz7wG6Av8VynYtoxUhpF1wMu-Ue_ verified below.

## 2026-12-07 07:34 - v3e program launched (tsre first)
- v3e-runners.tar.gz sha 28699054d531e59c277e70ea -> Drive 1cjrMIO0aa8OIWFkYF2bWPyVyOoienFmN verified. PREDICTION-RBF2 -> Drive 1DwCrf1FXe-FxVnhilGUFh_7iXvKPzwBL (frozen before any rbf2 run).
- Arms: v3e8=/tmp/hbe HOOKBRAKE_COMPACT_THRESHOLD_CHARS=8000, v3e12=12000 (env in hooks.json pre= AND run env). Pre-launch tsre passed (task=zod ts regression vs prediction). Quota weekly 32%, 5h 31%.
- tsre launched 07:34 (rounds_tsre.py ROOT /tmp/tsre, 2 arms x 10 + smokes). Queue: tsre -> rbfe -> rbf2 (bare+v3e8+v3e12) -> ci8e -> gtfe.

## 2026-12-07 08:01 - tsre runner bug fixed + relaunched
- rounds_tsre/rbfe/ci8e/gtfe kept old ROOT (regex missed '/progress-' slash) and tag-name mismatch vs drivers: fixed all 5 rounds files (ROOT=/tmp/<tag>e roots, driver-matching log naming, hooks check a != 'bare'). No counted rounds ran pre-fix (crashed in smoke grade write; smoke round re-run legitimate, uncounted).
- v3e-runners-v2.tar.gz sha b1d09fdbee6ada9a39eeaa48 -> Drive 1gAY2qhhonqZszSZk1DdAvxQj90wVhaTz verified (supersedes 1cjrMIO0aa8OIWFkYF2bWPyVyOoienFmN).
- tsre relaunched 08:00; smoke v3e8 PASS hooks=True $0.0322.

## 2026-12-07 09:56 - tsre FINAL: NO CLAIM both arms; prediction MISSED honestly; call-count root cause
- v3e8: 10/10 PASS, 2,048,662 tok $0.6048, mean-pair 1.235 CI(1.158,1.312). v3e12: 10/10 PASS, 2,061,869 tok $0.5112, mean-pair 1.245 CI(1.139,1.351). Both NO CLAIM vs frozen tsr bare.
- Digest confirmed OFF in both arms (0 compacted outputs, 0 hook markers, out_chars 12.9k/12.8k <= bare 13.9k; items/cmds equal). Trajectory parity achieved.
- RESIDUAL LOSS = API-call-count inflation: rollout token_usage_records (per-call): bare 6-9 calls/round (avg 8.3), v3e8 9-11 (10.0), v3e12 8-12 (10.4), v3cf 8-13 (10.5). Base context identical (first call 17,673 bare vs 17,677 v3e8). Each extra call re-bills ~18-22k. So v3c-r tsr 1.336 = ~1.22x extra calls x ~1.09x digest inflation; v3e removed only the digest part.
- Prediction v2 said tsr ~0.97-1.06 parity: MISSED (both arms ~1.24). Reported honestly; threshold fix alone does not restore cost parity on tsr.
- Backup tsre-batch.tar.gz sha 15a2e111f0c59326f5a401af -> Drive 19ey0J-LY3uNkX6209xtSTWITxVbnu3Lg verified. Sheet A33:L34. rbfe launched 09:56.

## 2026-12-07 09:56 - main: investigate extra API calls as next fix target (turbo)
After rbfe/rbf2/ci8e/gtfe: (a) analyze what the early extra calls do in hook sessions (hook init, wrapped-command output, approval/sandbox handling, reasoning about wrapped commands) from rollout records; (b) test a hooks-installed-but-PASSIVE arm (hook present, digest off, autowrap off) to isolate installation overhead; (c) build switchable fix + tests + branch + Drive verify + frozen prediction first.

## 10:20 Dec 7 — RBFE FINAL (hexyl rust-build-fix, v3e threshold arms n=10 each vs frozen /tmp/rbfr bare)
- v3e@8k: 10/10 PASS, mean-pair 1.448 CI(1.244,1.651) NO CLAIM (worse than v3c-r 1.232). tokens in 1,415,413 cached 1,290,880 uncached 124,533 out 4,522 cost $0.4234
- v3e@12k: 10/10 PASS, mean-pair 1.244 CI(1.051,1.437) NO CLAIM (~flat vs v3c-r). tokens in 1,204,042 cached 1,091,072 uncached 112,970 out 4,042 cost $0.3755
- frozen bare: 10/10 mean 99,418 cost $0.3309
- Digest confirmed OFF both arms (0 compacted, 0 markers). API calls/round: bare 5.6, v3e8 7.1, v3e12 6.2 -> residual loss is call-count inflation, not digest.
- Prediction (parity ~1.0) MISSED on rbf too - honest miss.
- Backup: /tmp/rbfe-batch.tar.gz sha 1f234a0fdf0ba161554fbadd -> Drive 1kvLC7fl4lVlBuEOw6lw42PFv1SVuJo63, download-hash verified.
- Sheet rows A35:L36.

## 10:40 Dec 7 — RBF2 FINAL (statcrab rust-build-fix-2, 22.3k cargo output, bare n=10 + v3e arms n=10 each)
- bare: 10/10 PASS, mean total 137,979, $0.5577
- v3e@8k: 10/10 PASS, mean-pair 0.826 CI(0.739,0.913) CLAIM. in 1,128,361 cached 1,017,600 uncached 110,761 out 4,102 cost $0.3643
- v3e@12k: 10/10 PASS, mean-pair 0.898 CI(0.796,0.999) CLAIM. in 1,226,614 cached 1,107,456 uncached 119,158 out 4,194 cost $0.3910
- PREDICTION-RBF2 said CLAIM both arms (~0.70-0.85): v3e8 landed in band, v3e12 slightly above it (0.898) but CI upper 0.999 - CLAIM stands, honest note.
- Digest-win boundary now: 22.3k rbf2 0.83-0.90, 26.1k gtf 0.736, 56.6k jsbf 0.918; losses only 4-5.4k tsr/rbf.
- Backup: rbf2-batch.tar.gz sha 575f018ec9347dca1b283e80 -> Drive 1pAdGwsSihgEJ36Y5sq6QLrIc13FB9agC verified
- Sheet rows A37:L38.

## 10:33 Dec 7 — v4 stream-cutoff wrapper BUILT (commit 933b00d, branch review/v4-stream PUSHED)
- HOOKBRAKE_WRAP_MODE=stream opt-in, fail-safe default hold; 13 new tests; extracted /tmp/hbv4
- Source tar sha 44f54f73b645725f27afeab7 -> Drive 1_SXZz9UN8xNqXYgMPkrAS86zWqZD5UTF verified
- PREDICTION-V4-STREAM frozen BEFORE any v4 run: Drive 1AKESQ55R3KvjYt8AeKZWVa5IBiQE7CHE

## 10:46 Dec 7 — CONCURRENCY CONTAMINATION FOUND + protocol corrected
- From 10:30 I ran pasv + v4b (+ rbf2 tail) CONCURRENTLY. Frozen baselines and all counted batches ran solo.
- Evidence: pasv tsr calls/round 8,14,15,14,11 vs frozen bare ~8; v4 tsr smoke 330k tokens vs bare ~163k. rbf2 bare tokens pre-10:30 [56k,118k,122k] vs post [124k..152k] (+~15%); hook arms flat. Direction biases hook/bare ratios DOWN (toward claim).
- Action: killed both drivers, moved /tmp/pasv -> /tmp/pasv-concurrent and /tmp/v4b -> /tmp/v4b-concurrent (nothing deleted). Relaunched v4 tsr+rbf SOLO (/tmp/v4b, rounds_v4.py). New protocol: ONE batch at a time, strictly sequential, forever.
- rbf2 CLAIM caveat: stands as measured under the frozen rule, but bare-arm late rounds overlapped pasv/v4b; a solo bare-verify rerun (n=10) is queued after pasv to firm the claim.

## 11:13 Dec 7 — V4-TSR-RBF FINAL (stream-cutoff, solo batch, all PASS)
- tsr v4s: 10/10 PASS mean-pair 1.110 CI(0.988,1.232) NO CLAIM (parity target 0.97-1.06 MISSED, but CI includes 1.0; improved from v3c-r 1.336). in 1,822,140 cached 1,676,160 uncached 145,980 out 6,492 cost $0.5245
- rbf v4s: 10/10 PASS mean-pair 1.294 CI(1.198,1.389) NO CLAIM (parity MISSED; WORSE than v3c-r 1.232 because v3c's digest of the 4.4k output saved tokens that offset its extra calls; v4 saves nothing on sub-cutoff output by design). in 1,268,162 cached 1,174,272 uncached 93,890 out 4,373 cost $0.3489
- Rollout behavior: artifact_cats 0 (was 1.3/1.0), empty_polls tsr 0.9 (v3e 2.1, bare 0.3), rbf 0.1 (bare 0.0). Calls: tsr 8.9 vs bare 8.0; rbf 6.6 vs bare 5.0.
- Residual mechanism MEASURED: wrapper startup ~0.2-0.45s (python+imports; run_wrapped_command itself 3ms) pushes borderline commands (cargo build ~0.6-1.0s) past the 1000ms yield boundary -> session stays open -> +1 poll-call each, each re-billing ~17-18k context. Evidence: v4 rbf polls 2.4 vs bare 0.7, poll right after cargo build.
- Full pytest suite: 744 passed, 1 skipped, 5302 subtests.
- Backup: v4b-tsr-rbf-batch.tar.gz sha 1be6e7a842d0a23c2bd9cd42 -> Drive 1X3digjlQYBrzES-qqEajM_oLgd3TNwf- verified

## 11:28 Dec 7 — PASV passive pilot FINAL (hook installed, NO_AUTOWRAP=1, no rewrite/wrap/digest; solo; n=5 each; PILOT HINTS)
- tsr pasv: 5/5 PASS, mean-pair 0.995 CI(0.769,1.222) vs frozen bare runs 1-5. Calls/round [7,8,8,8,9] avg 8.0 = bare 8.0. Installation FREE on tsr. Prediction A (0.95-1.08) MET on tsr.
- rbf pasv: 5/5 PASS, mean-pair 1.358 CI(1.026,1.690). Calls/round [6,6,7,8,8] avg 7.0 vs bare 5.0. Installation ALONE costs ~+36% on rbf. Prediction A MISSED on rbf.
- Conclusion: overhead = wrap layer (fixed by v4 stream) + rbf-only passive layer (+2 calls/round, cause under investigation).
- Backup: pasv-batch.tar.gz sha 171030e8e472522bf3bc032e -> Drive 1o4cLE0DBJLaXuLoEShmfbEqMWcBR4faT verified

## 11:37 Dec 7 — RBF2V BARE-VERIFY FINAL (solo, all PASS) + rbf2 verdicts corrected
- Fresh bare n=10 (fresh seed ORDER, block prompts verified identical per block): mean_total 128,460 (median 128,611, sd 17,645), cost $0.5171. Frozen old bare mean 137,979 -> -6.9%; old late rounds (6-10: 140k-145k) visibly inflated by the 10:30-10:46 concurrency overlap. Contamination direction confirmed.
- CORRECTED v3e8 vs verify bare: mean-pair 0.894 CI(0.796,0.992) -> CLAIM HOLDS (was 0.826/0.913).
- CORRECTED v3e12 vs verify bare: mean-pair 0.962 CI(0.894,1.029) -> NO CLAIM (row A38 CLAIM REVOKED).
- Backup rbf2v-batch.tar.gz sha 2eee136b13d445e31798f0ac -> Drive 1lfdFhqKblewaK6p8xVxel_CPz_Pr3teD download-hash verified. Sheet rows A74:L76 (sheet's true next-free was 74, not 43).

## 11:41 Dec 7 — V4.1 lazy-startup built, frozen, launched
- Code: lazy imports in cli.py (audit/ceiling/compactor/installer/redactor/wrapper off hot path) + wrapper.py (compactor/redactor/prefetch/rerun_delta via first-use loader). Suite 744 passed, 1 skipped, 5302 subtests.
- Startup measured: hook pre-tool median 114ms (was ~211); wrap-stream on fixtures zod ~151ms, hexyl ~133ms. (Earlier 378ms wrap-stream reading was contention from the rbf2v batch underneath; clean re-bench shows no stream-vs-hold regression.)
- Commit fdfface, branch review/v41-lazy-startup PUSHED. Extract /tmp/hbv41; src tar sha 0081b2948002be1035d0e73b -> Drive 1OmmnbdMHcxwDPlROOZHAa0cMYtDF_auH verified.
- PREDICTION-V41 frozen BEFORE any counted run -> Drive 1Y_pdV3hkJPPrVzuHFxWahf_yco90tE0H. Predictions: B rbf mean-pair <=1.15; C tsr 0.97-1.08; D artifact_cats 0, empty_polls ~bare, calls tsr <=8.5 rbf <=6.0.
- Runner drive_v41.py+rounds_v41.py tar sha ee88e0d01e99f8c39816fff6 -> Drive 1tKPnqIZNmrkjkQhRRyma5MiFeXVJaNzz verified BEFORE use. Pre-launch check: task.md words match prediction scope (hexyl rust-build-fix, zod ts-regression).
- Batch /tmp/v41b launched 11:40 solo (pid 3607). tsr smoke PASS hooks_ok, dp running. Quota at launch: weekly 44% used.

## 12:30 Dec 7 — V41-TSR-RBF FINAL (solo, all PASS) — predictions MISSED, honest negative
- tsr v41s: 10/10 PASS mean-pair 1.147 CI(0.976,1.319) NO CLAIM (prediction C 0.97-1.08 MISSED on point; CI includes 1.0). in 1,872,045 cached 1,699,456 uncached 172,589 out 6,662 cost $0.5817. calls ~9.3 vs bare 8.0, polls ~5.5 vs 3.8, artifact_cats 0.
- rbf v41s: 10/10 PASS mean-pair 1.415 CI(1.190,1.641) NO CLAIM (prediction B <=1.15 MISSED; worse than v4 1.294). in 1,374,823 cached 1,255,936 uncached 118,887 out 4,486 cost $0.4082. calls 7.0 vs bare 5.0, polls 3.7 vs 0.7, artifact_cats 0.
- KEY FINDING: cutting hook startup 211->114ms (wrap ~130-150ms on fixtures) did NOT reduce calls/polls. The startup-in-yield-window hypothesis is weakened as the binding cause of the rbf passive-layer +2 calls. Extra polls persist even at ~130ms startup.
- One duplicate tsr block-2 rollout exists from the sandbox-kill redo; the stale one was excluded from token sums (runner overwrote jsonl) but shows in rollout grep.
- Backup v41b-batch.tar.gz sha 251a0be8bac8bf685ae24e88 -> Drive 1DlGY9aW9u5KCGe-cYdHtPC465ZQCWUWO verified. Sheet A77:L78.

## 12:33 Dec 7 — STEP 1 timeline root cause (reported to main) + main priority change 12:30
- Main 12:30: binding cause FIRST, then v4 queue. Steps: timeline instrumentation; inert-hook arm n=5 rbf (+sleep dose arms); Codex source check on hook handling.
- MECHANISM (proven, /tmp/lr/timeline_an.py): Codex exec ~10s inline-completion cap; crossing it -> session chunk + write_stdin polls (1 API call each). rbf bare (05:29 IST) cargo build 8.5s inline, polls 0.7/r; pasv (11:21) 10.3s capped polls 2.6/r; v41 (12:18) 10.3s capped polls 2.7/r. Task selectivity explained: tsr jest always sessions; rbf2 <2s commands never cross; rbf sits on the 10s boundary.
- CONFOUND flagged: wall inflation 8.5->10.3s correlates with time-of-day; frozen bare ran 05:29 IST, all hook arms midday. No same-hour bare-vs-hook pair. PREDICTION-INERT (Drive 18dJoBMSvA_CY-RQJlflaV2mOpFOevsrx) frozen 12:31 but NEEDS v2 amendment adding a fresh interleaved bare block before counted runs.
- Also learned: write_stdin serves BOTH empty polls (chars:"") and typing next commands into open sessions; classifier patched to count only EMPTY polls as EPOLL.

## 12:50 Dec 7 — INRT FINAL (n=5x2 interleaved, solo, all PASS) — BINDING CAUSE FOUND
- Fresh bare vs inert hook, same hour: polls 2.2 vs 2.8/round; cargo wall 10.2s both; tokens mean-pair 0.961 CI(0.773,1.148). INERT HOOK IS FREE. P1 confirmed.
- DRIFT measured: fresh bare vs 05:29 frozen bare = 1.312 CI(1.156,1.468). Machine ~30% slower midday + Codex yield_time_ms default 10,000 (VERIFIED openai/codex rust-v0.174.0 unified_exec.rs L85,123-124; MAX 30_000 mod.rs L79-85) = the "+2 calls/round on rbf" story. Wrapper adds only ~0.1s wall.
- CONFOUNDED (drift artifact, WITHDRAWN as hook-cost evidence): rbf rbfe 1.448/1.244, pasv 1.358, v4-rbf 1.294, v41-rbf 1.415; tsr frozen-baseline comparisons (tsr bare ran 01:06 IST). Internally valid (own interleaved bare): suite claims + rbf v3c-r + rbf2 corrected.
- Main 12:50 TURBO: freeze+run V42 (yield-hint + same-hour v41s vs fresh bare rbf n=5), then v4 gtf/ci8/rbf2 with interleaved fresh bare, re-check tsr with fresh bare; mark confounded numbers withdrawn.
- Backup inrt-batch.tar.gz sha 900a6941e881fcf01902617e -> Drive 1xUN5lqxuREg8fJN78lF_f25xFrlt4s-F verified. Runner tar Drive 1PmrLHLi57spHDDn0vUTq2Qv7KxBV8bL3.

## 13:13 Dec 7 — V42 FINAL (n=5x3 interleaved, solo, all PASS) — yield-hint works
- bare: polls 2.6/r, $0.2418. v41s: mean-pair 0.914 CI(0.807,1.021), polls 2.4/r, $0.2108 — Q1 MET (parity same-hour; 1.415 was drift, WITHDRAWN). yhint: mean-pair 0.914 CI(0.780,1.048), polls 1.0/r, $0.2032 (-16% vs bare priced) — Q2 MET (polls <=1.0; model passed yield_time_ms:30000 6x/5 rollouts), Q3 MET on point (band 0.80-0.95).
- additionalContext accepted at runtime on 0.174.0 (no hook errors in smoke err.txt; schema verified codex-rs/hooks/schema.rs; PR #20692 merged).
- Backup v42-batch.tar.gz sha 7914404887657e20e2597b71 -> Drive 1Bf0gmqx_jcj6iO2TwnaZofHFRKw7ZXYG verified. Sheet A81:L83. PREDICTION-V42 Drive 1kkl1bTCRpH66cYxZrTF7c43D9c1d_0dR. Runner tar Drive 1fasQhUPZkBuvNchGu__pztOdktmpgrdL.

## 13:35 Dec 7 — V4-GTF-FRESH FINAL (n=10x2 interleaved, solo, all PASS) — NO CLAIM
- v4s vs SAME-batch bare: mean-pair 0.925 CI(0.820,1.029) NO CLAIM (R1 band 0.75-0.92 missed on point by a hair; blocks 6/9/10 went 1.10-1.15). Polls 1.1 vs bare 1.0 (R2 MET, no poll tax). bare $0.5264 v4s $0.4591.
- Drift on gtf: fresh bare vs old frozen bare 0.949 CI(0.746,1.152) - no significant gtf drift (unlike rbf 1.312). v4s vs old frozen bare 0.901 CI(0.628,1.173).
- Honest note: suite-era v3c hold-digest claim was 0.736 on gtf; v4 stream passes the first 12k through live, so ~12k/round stays re-billed - the stream design trades some digest edge for eliminating artifact-cats/empty-polls.
- Backup v4gtf-batch.tar.gz sha 91da6cceedd4dc22aa5069c8 -> Drive 1JhoI0jgJBQ7sHYPMmjyxkyPpUNBHOk3O verified. Sheet A84:L85. PREDICTION-V4-GTF-FRESH Drive 1eWAxguRmLWtjQSKB_ubkYGMKbX-8skvG. Runner tar Drive 1P09vWoAMOwwsgXiaIlmVWIwoky21mGHL.
- Queued (predictions frozen, runners verified): v42tsr (Drive 1nbyTPPh4HiLr73TrYB3FzR_wnq2W47Eo; runner 10IwygGxUbURwD_8N11CLUKLECiMAz1TV), yh10 (Drive 1WHcnrIimtE9Y3FHFV473qUtgtQwPBm2U; runner 1zoWjYMoJ-DIaxRkjEB0iToxbW06VxFG9).

## 13:54 Dec 7 — PROVIDER 5H LIMIT: v42tsr paused mid-batch
- codexquota: 5h 100% limit_reached (resets ~15:17 IST), weekly 51% used. Runner self-stopped: /tmp/v42tsr/LIMIT-v42tsr.txt written at dp-bare-3 (exit 1, partial).
- v42tsr state: 3 smokes PASS + 11/15 dp done (blocks 1-2 complete, block 3 v41s+yhint done, bare-3 partial). Resume after reset: rm LIMIT marker + relaunch rounds_v42tsr.py (idempotent; bare-3 will redo).
- Resume wake created: wakeschedule-01M97SP5KJ0E2X78YETJRFZT1N at 15:20 IST +10min threshold, trigger on quota reset.
- Prediction+runner staged for yh10 too: Drive 1WHcnrIimtE9Y3FHFV473qUtgtQwPBm2U / 1zoWjYMoJ-DIaxRkjEB0iToxbW06VxFG9 (verified).

## 2026-12-07 14:03 IST - AGY (Antigravity) LOGIN SUCCESS
- User completed Google OAuth via live-link relay (3 attempts; first two missed the CLI's ~60s auth window due to launch/delivery desync; third synchronized: launch 14:02:08, paste 14:02:40, inject 14:03:04 -> SUCCESS).
- Probe `agy -p 'say hi' --model gemini-4-hydrogen --output-format json` returned status SUCCESS, conversation 8c50bd65-7f1e-4aa3-9ec3-6c3eef56babc, usage in=10555 out=26.
- Token persisted at ~/.gemini/antigravity-cli/antigravity-oauth-token (0600). CREDENTIAL - excluded from all backups.
- agy v1.5.25 at /tmp/agybin/agy; state dir ~/.gemini/antigravity-cli. agy now usable as a provider arm.

## 2026-12-07 14:05 IST - V4 CI8 + V4 RBF2 DRIVERS BUILT, PREDICTIONS FROZEN
- Built /tmp/lr/drive_v4ci8.py + rounds_v4ci8.py (ROOT=/tmp/v4ci8, arms bare+v4s stream thr12000, seed 20261207-v4ci8, grade_generic.sh) and /tmp/lr/drive_v4rbf2.py + rounds_v4rbf2.py (ROOT=/tmp/v4rbf2, arms bare+v4s stream thr12000, seed 20261207-v4rbf2, grade_cargo.sh). py_compile OK, ORDERs sane.
- Predictions frozen on Drive BEFORE any counted run: PREDICTION-V4-CI8 11zqgbq84Rpg8a6OKKpe_nAgSoQ8dH5_I (C1 0.75-0.90, C2 no poll tax, C3 drift); PREDICTION-V4-RBF2 1txG2FYm0LO0_DnOdEb640CFUvrWYf5dA (B1 0.85-1.05, B2 poll tax without yield-hint, B3 drift).
- Runner tar v4ci8-rbf2-runners.tar.gz Drive 1DVSpWAabcdNiZtzwvQijeOFDefKyk65b, sha256 9ded0cf8488f0bb32384c6e7bad985cbb6bf2ed01c554e0eb981b9a5f33ac390, download-hash VERIFIED.

## 2026-12-07 15:34 IST - V42TSR FINAL (tsr re-check, typescript, n=5x3, fresh interleaved bare)
- Resumed 15:23 after 5h quota reset (weekly 51%); batch DONE 15:31. All 15 dp runs PASS.
- bare: totals mean 163,630/round; polls 4.0/round; cost $0.2770.
- v41s: mean-pair 1.068 CI(0.884,1.253) - T1 band 0.93-1.08 mean INSIDE (parity-ish); polls 4.0; cost $0.2880.
- yhint: mean-pair 0.880 CI(0.744,1.017) - NO CLAIM (n=5 pilot); T3 band 0.80-0.97 MET on point; T2 MET polls 2.0 vs 4.0; T4 avoided (yield_time_ms:30000 in 5/5 rollouts, verified in exec inputs; final jest 11.5s inline); cheapest $0.2387.
- Mechanism: tsr bare model passes yield_time_ms:1000 on jest -> 1.2s yield -> session -> 4 polls/round; hint converts final jest to 30s inline.
- Sheet A86:L88; backup Drive 1olWbwNQDrIXUsrYPDq_Qax0YjGZTakGH sha f4c7f1ec5654df529e991442216bf9d24a672f624a6fe82f2722b3e3a689759d verified. Sheet next free A89.

## 2026-12-07 15:36 IST - TSRYH10 STAGED (tsr yhint n=10 claim test, queue add per main 15:35)
- Built /tmp/lr/drive_tsryh10.py + rounds_tsryh10.py (ROOT=/tmp/tsryh10, arms bare+yhint, tsr fixture, grade_jest.sh, seed 20261207-tsryh10). Compile OK, ORDER sane.
- PREDICTION-TSRYH-10 frozen on Drive BEFORE any run: 1nolxE3Cj_r4I89ReI_iyKmh9Yha2KiXA (S1 0.78-0.93, S2 polls <= bare-1.0, S3 yield30000 >=6/10).
- Runner tar Drive 16TmZ8V6QXP9svSv7NzaKqnYgeG1stZk4 sha dab292c5e54696e80942484d80ce8d10506d526bbac151cb8477047070c73a0d, download-hash VERIFIED.
- QUEUE now: yh10 (RUNNING) -> tsryh10 -> v4ci8 -> v4rbf2. Launch: mkdir -p /tmp/tsryh10 && cd /tmp/lr && setsid nohup python3 rounds_tsryh10.py >> /tmp/tsryh10/batch.log 2>&1 < /dev/null &

## 2026-12-07 15:58 IST - YH10 FINAL: CLAIM (rbf yhint n=10, fresh interleaved bare)
- mean-pair 0.875 CI95(0.752,0.998) vs same-batch bare; CI upper < 1.00 AND honest pass 10/10 = bare 10/10 -> CLAIM under frozen rule. FIRST n=10 claim for the yield-hint.
- Y1 MET (0.875 in 0.80-0.95), Y2 MET (polls 0.0 vs bare 0.9/round), Y3 MET (yield_time_ms:30000 in 10/10 rollouts, verified).
- Per-block: 1.00-1.08 parity on fast blocks, 0.55-0.80 wins on slow-build blocks (insurance mechanism).
- Totals: bare 1,100,649 (mean 110,065/r) vs yhint 946,797 (94,680/r) = -15.4k tokens/round. Priced: bare $0.4271 vs yhint $0.4049 (-5.2%; saved tokens mostly cached context).
- Sheet A89:L90; backup Drive 1tQltQfSZbMSVNI3JRIygswHtr4ZpELgS sha e3c2f5081dd309bac712219526aa9c0c12fcc515654fe57b50f5aeaedf9b183f verified. Next free row A91.
- USER DECISION (main 15:51): full Codex pause after yh10. tsryh10/v4ci8/v4rbf2 stay staged; no launches until main says.

## 2026-12-07 16:22 IST - GITHUB ARCHIVE PUSH (user-approved)
- Branch results/2026-12-07-guarded-tests pushed to github.com/appu2712/hookbrake: 150 files under experiments/2026-12-07/ (results, runners, src snapshots, scripts, 17 predictions, OVERNIGHT-LOG). No force push; main untouched.
- Verified: fresh GitHub archive sha-matches local (yh10 tar e3c2f508...). Secret scrub clean (only synthetic redactor fixtures; codexquota.py embeds nothing). Fixtures + tsr-nm 84MB stay on Drive (size). PR creation blocked: PAT lacks pull-request scope (403).

## 2026-12-08 11:00 IST - TSRYH10 BATCH DONE + CLAIM
- tsr yield-hint n=10x2 interleaved (PREDICTION-TSRYH-10, Drive 1nolxE3Cj_r4I89ReI_iyKmh9Yha2KiXA). Ran 10:29-10:57 solo, 22/22 PASS.
- CLAIM per frozen rule: mean-pair 0.807 CI95(0.744,0.869) vs same-batch bare, CI upper < 1.00 AND pass 10/10=10/10.
- S1 MET (band 0.78-0.93, point 0.807). S2 MET: polls 2.9 vs bare 4.9/round. S3 MET: yield_time_ms:30000 in 10/10 yhint rollouts.
- Saved 38,051 tok/round (yhint 155,648 vs bare 193,699 mean). Priced -16.9% ($0.4838 vs $0.5820, gpt-6.2-sol $2.00/$0.10/$10.00).
- Backup: Drive 19ilI_FBDKKYSbUHaNYGyWS1RmPtekbdv (tsryh10-backup-2026-12-08.tar.gz, 1,212,651 B) sha256 6497343fb3fc0121fa91f027a29c0090e221d70d6ec581f763afb55d095d3518 download-verified.
- Sheet rows A91:L92 (bare control + yhint). FINAL sent to main 10:59.
- Quota after batch: 5h 13% used, weekly 85% used, limit_reached False.

## 2026-12-08 11:10 IST - V4CI8 BATCH DONE - NO CLAIM (C1 missed)
- v4 stream@12k on ci8 (shelfdb python test-fix) n=10x2 interleaved (PREDICTION-V4-CI8, Drive 11zqgbq84Rpg8a6OKKpe_nAgSoQ8dH5_I). Ran 11:01-11:08 solo, 22/22 PASS.
- NO CLAIM: v4s mean-pair 1.096 CI95(1.033,1.159) vs same-batch bare - significantly WORSE (+9.6%); C1 band 0.75-0.90 missed.
- C2 MET: polls 0.0 = bare 0.0/round (no poll tax). C3 MET: no drift, fresh bare 110,290 vs old frozen 111,271 = 0.991.
- Cause: v4s re-ran pytest 4.5x/run vs bare 1.9x (digest loses failure detail); re-bills outweigh digest savings. v3e12 ci8 0.806 claim does not transfer to v4 stream on ci8.
- Priced: v4s $0.4964 vs bare $0.5070 (-2.1%, cache mix only; token metric lost).
- Backup: Drive 1DacnSGBVEccUMz-HerabM077_rcbps1c (v4ci8-backup-2026-12-08.tar.gz, 175,511 B) sha256 2f11d6d2a933167915746fc65112b75c231bf5096791002e0b606217e92579fe download-verified.
- Sheet rows A93:L94. FINAL to main follows.

## 2026-12-08 11:18 IST - V4RBF2 BATCH DONE - CLAIM
- v4 stream@12k on rbf2 (statcrab rust build-fix) n=10x2 interleaved (PREDICTION-V4-RBF2, Drive 1txG2FYm0LO0_DnOdEb640CFUvrWYf5dA). Ran 11:11-11:17 solo, 22/22 PASS.
- CLAIM: mean-pair 0.873 CI95(0.753,0.993) vs same-batch bare, CI upper < 1.00 AND pass 10/10=10/10. B1 MET (0.85-1.05, point 0.873). B2 NOT TRIGGERED (0 poll-boundary crossings this hour, polls 0.0 vs 0.0). B3 MET: drift 1.014 vs rbf2v bare.
- Saved 17,226 tok/round (v4s 113,085 vs bare 130,310 mean). Priced -12.7% ($0.4174 vs $0.4783). Pair 1 lost 1.245, other 9 saved 0.642-0.962.
- Backup: Drive 1FFhoRN2ewv3bd9Kzu10Rhg_02cNGx-9h (v4rbf2-backup-2026-12-08.tar.gz, 106,729 B) sha256 12d9f80c62ba2da4c493b5150e832364c2dbdb84e10abc4c009059862694b50c download-verified.
- Sheet rows A95:L96. Codex queue empty; next: ci8 fix root-cause + fix test per user 11:17 "Analyse properly and test the fix".

## 2026-12-08 11:31 IST - V4FCI8 FIX TEST DONE - FIXED (parity per frozen bands)
- v4f fixed-stream (F1 2x min-savings gate + F2 held-tail digest, /tmp/hbv4f/src) on ci8 (shelfdb python test-fix) n=10x2 interleaved (PREDICTION-V4F-CI8, Drive 1XC8Jv2FZNYBSNZYrdDWviJzLSbcglQ63, frozen 11:22 BEFORE any counted run; runner tar Drive 1tBmJUsjkn7uE8SzwshJ9H5f9WRsu7TJo sha 7aa05dde81dd6048 verified before use). Ran 11:22-11:30 solo, 22/22 PASS.
- Root cause fixed (v4ci8 loss 1.096): near-threshold ci.log reads (13.5k) got stream head + 0.91 digest of FULL output incl. head re-cover = +23% model-visible chars, re-billed every later call.
- X1 MET: mean-pair 1.001 CI95(0.806,1.195), point in 0.95-1.05, CI incl 1.0 -> FIXED, tax gone. NO CLAIM (parity is the design point).
- X2 MET: out-chars 22,260 vs bare 22,009 = +1.1% (v4s +23%). X3 MET: polls 0/0, fail-views 10/10 both.
- Bimodality note: pairs 1-6 saved (0.647-1.018), pairs 7-10 lost (1.276-1.320); both arms shifted level mid-batch, hook constant -> model-strategy drift.
- Priced -6.0% ($0.4177 vs $0.4443).
- Backup: Drive 1kR4j3QI5IEPhoGVhc6sNa9y4bAl8fjim (v4fci8-backup-2026-12-08.tar.gz, 165,762 B) sha256 ca14ba97518265d225cab3c8ea422bde6396991d1a8b981c68c5c8fa34ce6cc9 download-verified.
- Sheet rows A97:L98. FINAL to main follows. Codex queue EMPTY; next agy stream per user directive.

## 2026-12-08 11:44 - V4FY2 stacked v4f+yhint on rbf2 (statcrab): NO CLAIM, parity, YS1 missed
- User-approved #1 (main 11:34). Frozen PREDICTION-V4FY2 Drive 1p6tT9_OnsBcJgZ-9DqmiI_AZFI9DaG-9 (frozen 11:35 before counted runs). Runner tar Drive 1LzTQ9sDtSauTIXrgzhOSWDg_bwBw0ceB sha 066ea21348d13ae0 verified before use.
- Result: mean-pair 1.013 CI95(0.879,1.147) - CI includes 1.00, NO CLAIM. YS1 (0.75-0.90) MISSED above. YS2 MET (polls 0.0=0.0). YS3: hint heeded 10/10 (yield_time_ms:30000 in every v4fy rollout), no 10s crossings so poll-removal untriggered. Pass 10/10=10/10, smokes PASS (22/22).
- ROOT CAUSE of miss: v4f F1 2x gate (24k) held the digest OUT of rbf2's 22,217-char cargo outputs (state.db evidence: every v4fy run max_out 22,217-22,218, all passed through). v4rbf2's 0.873 win came from digesting exactly those outputs (v4 has no gate, engages >12k; its home db shows same 22,217 digested). Stack as configured = bare + inert hint. F1 gate at 2x is too conservative: ci8 loss was at 13.5k (1.1x), rbf2 win at 22.2k (1.85x).
- Priced: bare $0.4017 vs v4fy $0.4368 = +8.7% (uncached +16.8%, cached -2.4%, out -5.4%). Pairs: 6 saved (0.768-0.989), 4 lost (1.022-1.461).
- Backup Drive 12ov3TO9Gyx7-l3npnDtxvozBurwMnDBx sha 16f2a89536e8d9fd (download-hash verified). Sheet A99. NEXT: v4g = profitability gate (compact-then-compare, engage only if digest actually smaller), offline-verify on captured 22,217 + 13,506 artifacts, freeze, test.

## 2026-12-08 11:55 - V4G built + offline-verified; AGV4F smoke incident x2, fixed, relaunched v3
- V4G (/tmp/hbv4g/src): profit gate replaces size2x + explicit switch surface (stream_digest, digest_gate none|size2x|profit default profit, yield_hint) in config.py (operator-only, env HOOKBRAKE_STREAM_DIGEST/HOOKBRAKE_DIGEST_GATE/HOOKBRAKE_YIELD_HINT, invalid keeps default) + per-session switches-<session>.json evidence written by wrapper. Offline: 22,217 cargo -> ENGAGE 11,916 (-46%); 13,491 ci8 -> engage 12,478 < raw; 31,072 incompressible -> passthrough-profit; size2x on 22,217 -> passthrough (v4fy2 regression control); switch off -> passthrough; bogus gate -> default. Full v4-stream branch suite vs v4g tree: 744 passed 1 skipped 5302 subtests.
- AGV4F smoke incident: v4f smoke failed FAIL_ast_screen TWICE. Root cause: agy presets PYTHONPATH=/pkg/:/root/ for hook-spawned commands; hookbrake's autowrap rewrite (autowrap.py rewrite_run_command) emits `python -c ... wrap --cmd-file ...` with NO env, so wraps ran without hookbrake importable (ModuleNotFoundError blocked every run_command; model edited blind, patch tripped ast_screen on blinker import). Second latent bug: agy process env lacked HOOKBRAKE_HOME/WRAP_MODE/threshold, so even a working wrap would have run hold-mode default-home (wrong arm). Runner bug: smoke gate checked hooks.json presence, not grade. Fixes: (1) hookbrake package installed into /tmp/lr/venv-dep site-packages (import works under env -i); (2) drive_agv4f.py sets HOOKBRAKE_* into the agy process env for the v4f arm; (3) hook command is now single-arg bash /tmp/lr/hb_agy_hook.sh <home>; (4) smoke gate requires grade=PASS both arms + checks hb_agy_hook.sh in hooks.json. Failed smokes quarantined /tmp/agv4f-quarantine-1, -2 (nothing deleted). Runner tar v3 Drive 1HHPqAcmld3A1uLiW8ctoZdRmcYBtGdie sha 05d7884af6712743 (verified). Relaunched 11:54. PREDICTION-AGV4F (1a3t-0TGqsXa6ixFGwt_hWtwILmVpSl_n) unchanged - mechanics fix only.
- agy usage schema: input_tokens, output_tokens, thinking_tokens, cache_read_tokens, total_tokens (=input+output). cache_read reported alongside; no agy price table, priced n/a.

## 2026-12-08 11:59 - V4G2 runner prepped, PREDICTION-V4G frozen, agy-on-v4g approved
- PREDICTION-V4G frozen Drive 1tkJ0qxRDWUOd1oYAlmUJuGMfM-XZI12n (11:59, before any v4g2 counted run): v4g profit gate + yield-hint on rbf2, G1 0.75-0.90, G2 per-run switches-*.json evidence, G3 digest engages >=8/10 (vs 0/10 in v4fy2), G4 polls parity + hint heeded >=6/10. Same frozen claim rule.
- v4g2 runners (drive_v4g2.py + rounds_v4g2.py, from v4fy2 with HB=/tmp/hbv4g/src, ORDER seed 20261208-v4g2, marker V4G2 BATCH DONE; smoke gate hardened: grade=PASS required - agy lesson applied to Codex rig): tar Drive 1t04IiRPo4X68ioeTlp9Mvk3B_llkW5Em sha 7740e3f999f9d1 (download-hash verified). Launch only after agv4f finishes (solo).
- User approved (thumbs-up via main 11:58) a NEW agy batch on the v4g switch build with per-run switch records: queue agv4f -> v4g2 -> agvg (fresh frozen prediction when its turn comes).
- review/features branch inventory: session caps switches (session_caps_enabled/warn_only, max_steps/minutes/same_command, all caps 0=inert by default), package_check(+_block) exist there; branch lacks v2/v4 stream fields - integration merge pending.

## 2026-12-08 12:29 AGV4F BATCH DONE (agy + hookbrake v4f, flask-login, n=10 interleaved)
- mean-pair 0.947 CI95 (0.855, 1.038) vs same-batch fresh bare: NO CLAIM (CI includes 1.00). AG1 MET: point inside frozen parity band 0.90-1.05. AG2 MET: hooks fired all runs (state.db 11 sessions incl smoke, max output 29,203 chars), 10/10 PASS = bare. AG3 MET: full usage schema every run.
- Pairs: 8 saved (best pair7 0.635, 47,525 saved; bare-7 was a 130,280 outlier), 2 lost (pair9 1.212, -17,065; pair2 -1,408). Sums: total 853,837->792,921 (0.929); input 781,085->715,203; output 72,752->77,718; thinking 50,056->54,256; cache_read 5,005,915->5,049,010. agy tokens only, no price table.
- 3 redirect-digest artifacts (17k) show F3 path active on agy; direct outputs mostly under the 24k size2x gate on this task.
- 2 smoke-gate rig failures (FAIL_ast_screen) diagnosed as agy env bugs (PYTHONPATH preset + missing HOOKBRAKE_* env) and fixed before counted runs; quarantined /tmp/agv4f-quarantine-1,-2 (moved, not deleted).
- Backup Drive 1ltPzS7eVALwHIRGgKNmskjNMzrIewqQK sha 3f0975b7d2322dab2eb5082c5d3d66af6ec874963e01b197ce1fde4dc15d5619 (download-hash verified). Sheet A101:L102. Results /tmp/agv4f/agv4f-results.md.
- 12:28 V4G2 launched (rbf2, v4g profit-gate + yield-hint stack, PREDICTION-V4G 1tkJ0qxRDWUOd1oYAlmUJuGMfM-XZI12n). Marker 'V4G2 BATCH DONE'.

## 2026-12-08 12:42 V4G2 BATCH DONE (Codex rbf2, v4g profit-gate, n=10 interleaved)
- NO CLAIM: mean-pair 1.047 CI95 (0.903, 1.190). G1 MISSED (band 0.75-0.90). G2 MET (11 switches records). G3 MET (9 digest engagements). G4 NOT TESTED - rig left yield_hint=false (switches record caught it). Pass 10/10=10/10, hooks=True all runs. Priced -4.1% (cache mix, no claim).
- Pairs: 4 saved (0.789-0.905), 6 lost (1.003-1.333) - lost pairs are extra-turn variance, not wrap overhead.
- Backup Drive 1nRUez9xXwl3Q28lrNfGtsXLDjL7DPPf9 sha 6f363eb32eb28b7ef606fecdd606cd84ec3149d3658abc844527523110b62416 (verified). Sheet A103:L104.
- 12:41 FEATURE LEDGER sent: review/features branch actually has 12 optional features implemented + 103/103 new-feature tests pass; genuinely missing = per-project budgets/alerts, log retention/rotation, rate-limit warning, live validation, features<->stream integration merge, MSO fixture.
- 12:41 V4G3 launched: hint-on config-fix rerun under same PREDICTION-V4G (drive_v4g3.py sets HOOKBRAKE_YIELD_HINT=true; runner tar Drive 1ypU5CnNbQnnO18H8InuQELL1_-_54-v3 sha bbc609aa92ab497a verified). Codex quota 95% weekly used at launch.

## 2026-12-08 13:17 V4G3 BATCH DONE (Codex rbf2, v4g+hint stack replicate, n=10 interleaved)
- NO CLAIM: mean-pair 0.978 CI95 (0.858, 1.099). G1 missed (0.75-0.90). G2 MET (12 switches records, yield_hint:true). G3 MET (12 engagements). G4 MET 10/10 heeded - verified via real codex session rollouts (exec --json stream does not log exec params; my v4g2 zero-adoption claim was a wrong-file grep, correction sent).
- KEY CORRECTION: v4g2 also had the hint delivered + heeded 10/10 (rig-level injector fires independently of the wrapper yield_hint switch). v4g3 was not a needed config fix; it stands as an independent replicate. Both batches NO CLAIM on the stack.
- Pairs: 6 saved (0.719-0.986), 4 lost (1.061-1.208). Sums 0.965 tokens, priced -9.3% (cache mix, no claim). Pass 10/10=10/10.
- Backup Drive 1pgWxEXf3Ipq94ZgATWMAcxaG16h2tXy1 sha 8377b051558443b94ad50bd9786766ff6246226466d722f98bcbd6aba4e12dde. Sheet A105:L106. Codex weekly 97% used; no v4g4 (injector already wired - not needed).

## 2026-12-08 13:47 AGVG LAUNCHED (agy gemini-4-hydrogen + v4g profit-gate, flask-login, n=10 interleaved)
- PREDICTION-AGVG frozen to Drive 1PDSbFdwSgxRbp9NOvKgvLLCx0u0HgA2l BEFORE any counted run (AG1 parity 0.90-1.05, AG2 safety+switches records, AG3 usage schema, AG4 profit-gate correctness; claim rule unchanged).
- v4g tree in venv site-packages (v4f quarantined aside); runner tar Drive 1F7AOgGoyQrgOwVbF5Q9vgiBhkjL-7Vqg sha f16255f8a73f2ae1 (download-hash verified); pre-launch task-words check PASS (flask-login Werkzeug-3 upgrade vs prediction). Marker 'AGVG BATCH DONE', root /tmp/agvg.

## 2026-12-08 15:38 AGVG BATCH DONE (agy + v4g profit-gate, flask-login, n=10 interleaved)
- NO CLAIM - parity as predicted: mean-pair 0.996 CI95 (0.862, 1.131), AG1 MET (band 0.90-1.05). AG2 MET (10/10 PASS=PASS, hooks all runs, 11 switches records all True/profit). AG3 MET (schema all runs). AG4 MET (4 redirect-path engagements, digest<raw; no direct profit-gate engagement on this task).
- Pairs: 5 saved (0.721-0.945), 5 lost (1.021-1.304). Sums: total 0.984, input 0.997, output 0.877, thinking 0.865, cache_read 0.961.
- Backup Drive 18tHPZLbv9yHfzKIhPWSD0E8xCJQ_U7Qz sha 9eb09dd8a1a49a87edfc73d3c42204632b1d7c3bda8bfa87d47fd7d029940e85. Sheet A107:L108.
- Quota after: agy weekly 46% remaining, 5h 22% (resets ~16:45 IST); Codex 5h RESET (0% used), weekly still 97%.

## 2026-12-08 15:47 FEATURE #1 SHIPPED to review/features: per-project token budgets (budget)
- budgets.py: warn at 80%, block at 100% (warn-only default), cumulative input+output tokens per project (folder name) from local session logs (same source as report --by project), scans cached in home (default 120s), fail-safe via features.run_feature, off by default. Wired into wrapper.py after caps. Config: project_budget_enabled/project_token_budget/project_budget_warn_only/budget_scan_interval_secs.
- Tests: 11 new (test_budgets.py) all pass; FULL suite green: 508 + 103 = 611 tests, 4,604 subtests.
- Commit 1a70bb0 pushed to review/features (README + CHANGELOG updated). Push auth: vault "GitHub PAT (hookbrake push)" via write-file, file deleted after.

## 2026-12-08 15:49 FEATURE #2 SHIPPED to review/features: action-log retention/rotation (3e6dbf7)
- Size-triggered rotation (action_log_max_bytes, off default 0): archive named by head hash (collision-proof), new chain anchored to archive head; archives pruned past action_log_keep_archives (default 10). Manual `hookbrake log rotate`. Auto-rotate inside append.
- 7 new tests; full suite 618 passed + 4,604 subtests. Pushed HEAD:review/features.

## 16:26 IST - USER-FRIENDLY CONFIG SHIPPED (audit + build, user directive 16:23)
- Audit: config was hand-edited TOML only, no discovery command, typo'd keys silently ignored.
- Built on review/features (commit dde9bb9, pushed): `hookbrake features list/enable/disable` (13 features, plain-English, on/off state) + `hookbrake config get/set/unset/list` (validated, did-you-mean errors, writes ~/.hookbrake/config.toml). configui.py + CLI wiring + README + CHANGELOG. 13 new tests; full suite 631 passed + 4,604 subtests.
- Next in queue: rate-limit warning, features<->stream merge, MSO fixture.

## 16:54 IST - FEATURE #3 SHIPPED: rate-limit warning (commit 2a83db6, review/features)
- ratelimit.py: once-per-session output-signal warning (429/too-many-requests/quota/retry-after/throttling -> back-off advice) + hammering warning (same call 5x in 60s). Warn-only, off by default, fail-safe, HOOKBRAKE_DISABLE=ratelimit. Registered in features.py + configui (14 features now).
- 14 new tests; full suite 645 passed + 4,604 subtests green.
- Reel-repo comparison requirement added (main 16:52): short-output arm per tool, evidence only.

## 17:04 IST - LIVE VALIDATION 18/18 + two real bugs found and fixed (commit 4dbdfcc, review/features)
- Harness /tmp/lr/liveval.py: every optional feature exercised end-to-end through the real hook binary / real CLI, no model quota. 18/18 PASS: caps deny, package (real PyPI), mcp-cost, latency, style once/session, injection flag+quiet, mcp-vet flag+clean, log chain verify + rotation + manual rotate, firewall-ext bulk-delete, reasoning (683 real sessions), project-report, secret-scan, budget (warn at real usage from actual ~/.codex session logs + deny when warn_only off), ratelimit (429 + hammering), configui roundtrip (14 features listed).
- BUG 1 found+fixed: budget was wired only in wrapper.py (hook-mode users got nothing) -> wired into cli.py pre_tool with deny/warn via harness decision channel (+1 e2e test).
- BUG 2 found+fixed: ratelimit hammering check was shadowed by the loop breaker (breaker denies 3rd identical call; denied calls unrecorded, so the 5-repeat threshold could never fire) -> check moved before the breaker, default count 3, warning prepended to the breaker deny; wrapper prints it on stderr.
- Suite 646 passed + 4,604 subtests green.
