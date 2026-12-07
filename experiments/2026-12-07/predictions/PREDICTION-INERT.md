# PREDICTION-INERT — inert-hook + latency-dose arms on rbf, frozen before any counted run

Frozen at: 2026-12-07 ~12:32 IST, before any inrt/slp counted run.
Trigger: main 12:30 priority change — find the BINDING cause of the extra calls before
spending runs on v4 gtf/ci8/rbf2.

## Arms (rbf / hexyl rust-build-fix only, solo, strictly sequential)
- inrt: PreToolUse hook installed in .codex/hooks.json whose command is
  `python3 -c "import sys;sys.exit(0)"` — exits immediately, no stdout, no rewrite,
  no hookbrake import, no StateStore, no config. n=5. PILOT HINT level (n=5).
- slp100 / slp300 (ONLY IF inrt result is ambiguous or H2 needs the dose):
  same but `python3 -c "import time;time.sleep(0.1)"` / `time.sleep(0.3)`. n=5 each.
- Frozen baseline: /tmp/rbfr bare (calls 5.0/round, polls 0.7, empty 0.0), blocks 1-5
  for n=5 pilot pairing; block prompts verified identical by construction (same seed).

## Frozen metrics (primary = calls/round, from rollout token_usage_record counts)
- calls/round per arm vs bare 5.0; polls/round vs bare 0.7; artifact_cats (expect 0 —
  no wrapper in these arms).
- Secondary: mean-pair token ratio vs bare runs 1-5 (n=5 pilot convention: PILOT HINT,
  never a claim; the claim bar remains n=10 CI upper < 1.00 AND pass >= bare).

## Predictions
- P1 (Codex-side cost, H1): inrt calls/round >= 6.0 (vs bare 5.0). If P1 holds, the
  extra ~2 calls/round on rbf are Codex's own PreToolUse hook-handling overhead
  (process spawn per tool call inside the yield window / hook event handling),
  NOT hookbrake's work. Consequence: the honest fix is where-to-use — recommend the
  hook only for tasks with large outputs (>= ~22k chars, where the digest wins:
  rbf2 0.894 CI(0.796,0.992) CLAIM, gtf 0.736 CLAIM, jsbf 0.918) and not for
  small-output tasks (tsr/rbf) — stated with numbers, not as a bug fix.
- P2 (inrt free, H1 rejected): inrt calls/round ~5.0-5.5. Then hook WORK matters and
  the slp100/slp300 dose arms discriminate: latency hypothesis predicts calls
  increasing with sleep duration (5.0 -> ~6 -> ~7); if instead all sleep doses cost
  the same, the cause is hook-presence semantics (e.g. Codex treating hook-handled
  commands differently), not latency.
- P3 (tokens follow calls): each extra poll-call re-bills ~17-18k cached context on
  rbf, so inrt mean-pair lands ~1.05-1.15 under P1, ~1.00-1.05 under P2.

## Parallel no-spend work (no prediction needed, informs interpretation)
- Step 1: instrument rollout inter-call timelines (commands followed by polls, call
  boundaries) on rbf bare vs hook rollouts from existing sessions. No new runs.
- Step 3: verified Codex source/docs on PreToolUse handling (async execution? hook
  output events in rollouts?) — openai/codex repo, PRs #20527/#20692 already fetched.

## Discipline
Solo batches; runner tar -> Drive verify BEFORE use; pre-launch check task.md words
vs this doc; per-round saved/lost + priced cost (gpt-6.2-sol $2.00/$0.10/$10.00);
backup -> Drive + download-hash verify after; Sheet + OVERNIGHT-LOG; misses reported
as misses. Provider stop on usage-limit/rate-limit/credit/429 text.
