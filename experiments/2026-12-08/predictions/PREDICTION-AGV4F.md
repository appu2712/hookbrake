# PREDICTION-AGV4F - v4f stream@12k on Antigravity (flask-login-werkzeug3), interleaved fresh bare, frozen before any counted run

Frozen at: 2026-12-08 ~11:46 IST, before any agv4f counted run.
Part of the standing agy stream (user directive Dec 8 10:29: "and antigravity too" -
use agy plan quota fully, same rules; agy runs solo in Codex gaps, never concurrent).

## Why this batch
Antigravity has NO claim-level hook evidence yet (Dec 5 AGY predictions were stale:
they reused an old bare baseline, violating the interleaved-fresh-bare rule). This is
the first agy batch under the drift-controlled rules.

## Design
ONE batch, flask-login-werkzeug3 task (Python, flask-login fix; PACK=/tmp/flpack/
flask-login-werkzeug3, grader grade_generic.sh WHEELHOUSE=PACK/wh), solo, n=10 per
arm, arms interleaved per block (fresh ORDER seed 20261208-agv4f):
- bare: no hook.
- v4f: v4f stream@12k installed via hookbrake install --antigravity from
  /tmp/hbv4f/src (F1 2x gate + F2 held-tail digest) + env prefix.
Model gemini-4-hydrogen, effort high. agy has no price table - tokens only, priced
cost reported as n/a. Token counts from the agy json usage object (schema verified
from the smoke run; usage() extracts the token dict generically).

## Frozen rule (unchanged)
CLAIM requires: mean-pair CI95 upper < 1.00 AND honest pass count >= bare, computed
against the SAME-batch bare. Parity when CI includes 1.00. n=10 is the claim bar.
A rule change after this freeze = a NEW frozen prediction before any counted run.

## Predictions
- AG1 (primary): v4f mean-pair vs same-batch bare 0.90-1.05 (parity band). Basis:
  flask-login test outputs are small-to-medium; v4f's F1 gate will likely hold the
  digest out entirely, so the honest expectation is parity, with hook-safety
  (no loss, no crash, no hang) as the real thing being proven on agy.
- AG2 (hook safety on agy): all v4f runs exit_ok, grader PASS rate >= bare, hooks
  installed and firing (hooks.json captured per run), no LIMIT/error stops.
- AG3 (schema): the agy --output-format json usage object yields per-run token
  counts for every run (no zero-filled fields); if the schema differs, usage() is
  refined from the smoke BEFORE counted runs and noted here as an amendment-free
  mechanics fix (extraction only, no rule change).

## Discipline
Solo (Codex v4fy2 finished before launch; never concurrent). Runner tar -> Drive +
download-hash verify BEFORE use. Pre-launch check: task words vs this doc. Per-round
saved/lost absolute tokens with causes; priced cost n/a (no agy price table).
Backup -> Drive + download-hash verify after; Sheet + OVERNIGHT-LOG; misses reported
as misses; stop on usage-limit/rate-limit/credit/429 text (runner writes
LIMIT-agv4f.txt and exits).
