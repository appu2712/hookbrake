# Stage 1 of the live canary: inert equality and the real cost per run

Run 16 Dec 2026, 11:12-11:16 IST, on Codex CLI 0.177.4 (the manifest's pin; 0.178.0 was available and not taken).
Ten runs: five tasks, native and inert arms, one repeat. **726,534 provider tokens** against a hard cap of 750,000, so
the set finished inside the cap. Every run exited 0.

## Inert equality: SAME on all five tasks

`codex debug prompt-input` was rendered twice in the same workspace per task - once before hooks were installed, once
after `hookbrake install --codex` with every decision configured to pass through - and the two prompt-input lists were
compared after normalising message ids and timestamps, which are per-session identifiers rather than content.

| task | items | verdict |
| --- | --- | --- |
| debug-large-test-log | 7 | SAME |
| explore-build-log | 7 | SAME |
| small-decisive-error | 7 | SAME |
| short-output | 7 | SAME |
| full-output-required | 7 | SAME |

A first pass reported DIFF on all five. That was the harness, not the product: the two arms ran in differently named
directories, so the working path differed, and message ids and create_time values were not yet normalised. Re-run in
one directory with those normalised, every task is identical. Recorded because the first pass is the kind of result
that would otherwise be mistaken for a product defect.

## What each run cost, as the host reported it

| task | native (in + out) | inert (in + out) |
| --- | --- | --- |
| debug-large-test-log | 72,962 + 340 | 78,199 + 310 |
| explore-build-log | 76,997 + 353 | 49,885 + 193 |
| small-decisive-error | 161,664 + 701 | 85,146 + 390 |
| short-output | 49,494 + 183 | 49,898 + 179 |
| full-output-required | 49,468 + 222 | 49,767 + 183 |
| **total** | **412,384** | **314,150** |

Per run: mean **72,653 tokens**, range 49,677-162,365. Wall clock 12-35 s per run, 184 s for the ten.

Cached input was **686,696 of 726,534 input tokens, 94.5%**. The cap counted every input token conservatively; the
billed figure on a cache-discounting plan is materially lower, and this document does not estimate it.

## What this measures, and what it does not

It measures the host's own reported usage for these five tasks on this host and model, which is what stages 2 and 3
should be budgeted from instead of a band. It does not measure any saving: both arms are pass-through by design, so the
difference between 412,384 and 314,150 is **run-to-run variance in the agent's own trajectory, not an effect of the
product**. The spread is the headline for budgeting - the same task cost 161,664 in one arm and 85,146 in the other -
so stages 2 and 3 need repeats rather than a single pass per task.

## What looked wrong

- `codex exec --full-auto` does not exist in 0.177.4. Non-interactive runs need `-s workspace-write -c
  approval_policy="never"`, which the harness now uses; without it a command approval failed mid-run.
- The host reports `input_tokens`, `cached_input_tokens`, `output_tokens` and `reasoning_output_tokens`, but no
  `total_tokens`. Totals here are input + output, stated rather than assumed.
- One task (`small-decisive-error`) took three times the turns in one arm as the other. Nothing failed; it is why the
  per-run spread, not the mean, is the number to budget with.
