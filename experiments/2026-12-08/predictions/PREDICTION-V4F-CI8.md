# PREDICTION-V4F-CI8 — v4f (fixed stream) on ci8 with interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-08 ~11:23 IST, before any v4f-ci8 counted run.
Ordered by user 11:17 IST via main: "Analyse properly and test the fix" (re v4ci8 loss 1.096 CI95(1.033,1.159)).

## Root cause being fixed (from actual digests/rollouts, reported to main 11:20)
ci8's one big output (ci.log read, 13.4-14.1k chars) sits just over the 12,000-char
stream cutoff - the worst case for v4: stream head + marker + 0.90-0.92 ratio digest
of the FULL output (re-covering the streamed head) inflated model-visible chars to
12.4-20.4k (mean +23% vs bare per run) and every later call re-billed them. A
smaller secondary term: v4s viewed a failing pytest in 7/10 runs vs bare 4/10.

## The fix (v4f = /tmp/hbv4f/src, copy of /tmp/hbv4/src with wrapper.py edits)
- F1 minimum-savings gate: digest engages only when raw output > 2x cutoff (24k);
  between 12k and 24k the held remainder passes through untouched (model sees raw).
- F2 no duplication: when the digest engages it compacts only the HELD tail
  (combined[streamed:]), never the already-streamed head.
Offline validation BEFORE this freeze (no model): 14,006-char captured ci8 artifact
-> pass-through, seen 14,171 chars (raw + one marker line, no digest); 88,000-char
synthetic -> digest of held 80,072 only, seen 19,984, no duplicated head lines.

## Design
ONE batch, ci8 (shelfdb Python test-fix, same task as v4ci8) only, solo, n=10 per
arm, arms interleaved per block (fresh ORDER seed 20261208-v4fci8):
- bare: no hook.
- v4f: fixed stream-cutoff (HB_SRC=/tmp/hbv4f/src, stream mode, threshold 12000).
Primary comparison: v4f vs SAME-batch bare. Context-only contrast: v4s's 1.096 from
v4ci8 earlier today (cross-batch, reported, never claimed against).

## Frozen rule (unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, computed
against the SAME-batch bare. Parity when CI includes 1.00. n=10 is the claim bar.
A rule change after this freeze = a NEW frozen prediction before any counted run.

## Predictions
- X1 (tax removed, parity): v4f mean-pair vs same-batch bare 0.95-1.05, CI
  includes 1.00. Basis: on ci8 the only >12k output is the 13.5k ci.log read, which
  under F1 now passes through at bare cost; no far-over-threshold output exists to
  save from, so the fix should make the hook ~free here, not a win.
  Verdict: FIXED if the point lands in band and CI includes 1.00; TAX REMAINS if
  CI lower > 1.00; unexpected CLAIM if CI upper < 1.00 (reported honestly).
- X2 (no inflation): v4f model-visible output chars/run (jsonl aggregated_output)
  within bare +5% (v4s was +23%).
- X3 (no behavioral relapse): failing-pytest views ~ bare level (+/-1 of 10 runs);
  polls ~0 both arms (ci8 has no yield-boundary commands).

## Discipline
Solo; runner tar -> Drive verify BEFORE use; pre-launch check task.md words vs this
doc (Python test-fix task); per-round saved/lost + priced cost (gpt-6.2-sol
$2.00/$0.10/$10.00 per 1M uncached/cached/output); backup -> Drive + download-hash
verify after; Sheet + OVERNIGHT-LOG; misses reported as misses; stop on
usage-limit/rate-limit/credit/429 text.
