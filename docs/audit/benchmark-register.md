# Benchmark register

What has been measured, with the fixture and the command. **Nothing here is an end-to-end provider token saving.**
These are local, deterministic measurements of HookBrake's own behaviour, plus the calibration table behind the
token estimate. Provider-level savings need a live host and counted usage (see the unresolved-risk register).

## Measurement scripts (attached to the phase reports, not shipped in the package)

| Script | Measures | Fixture |
| --- | --- | --- |
| `measure_wrapper.py` | recorded chars-saved vs the payload actually printed | 22,639-char pytest log ending in a newline; prefetch stubbed to a 1,361-char block |
| `measure_all.py` | the phase A safety patches, one section each | inline fixtures described per section (caps fake store, private-index install command, MCP config with a marker-writing server, 3-record tampered log, raising feature, 100-item JSON, 40-row table) |
| `measure_phase_b.py` | A1-A8 accounting before/after | inline fixtures: one-char shrink, 200k->1k shrink, invalid inputs, legacy config key, 2,000 CJK chars, Claude log with output only, two checkouts called `proj`, future-stamped cache |

Run any of them with `HB_SRC=<src tree> python3 <script>`; the same script runs against `df5e974` and against the
fix, which is how every before/after in the registers was produced.

## Phase A results (`e2cd3af`)

| Finding | Before | After |
| --- | --- | --- |
| B1 | recorded 17,410 saved, 16,049 actually removed | 16,049 = 16,049 |
| B2 | 16-char `rg` result printed as 2,118 chars | byte-identical to raw `rg` |
| C1 | `deny=False`, warn `step-cap-warn` | `deny=True`, names time and repeat caps |
| C2 | 7-call cap warns at call 5 (71%) | warns at call 6 (85.7%) |
| C3 | 1 public PyPI lookup, reported missing | 0 lookups, reported unverifiable |
| C4 | marker written, exit 1 | exit 2, nothing started; `--trust-config` runs it |
| C5 | `rotated=True`, chain clean after | `rotated=False`, log untouched |
| C6 | `(RuntimeError: token=sk-live-SECRET123)` in stderr | `(RuntimeError)` |
| C12-C15 | decisive item/row dropped, `Infinity`, duplicate keys collapsed | all preserved or refused |

## Phase B results (`c16e72d`)

| Finding | Before | After |
| --- | --- | --- |
| A1 | 1-char shrink: `compact=True`, cost ratio 0.9648 | `compact=False`, "under one token" |
| A2 | cost ratio `-0.2815` | `0.0` (clamped) |
| A3 | negative counts and a 150% bar compacted | both refused as invalid |
| A4 | no `profit_gate_max_cost_ratio_pct`; legacy key 90 used as-is | legacy 90 carried into the new key with a warning |
| A5 | `estimate()` returns the int 500 for 2,000 CJK chars | `TokenEstimate(500, 500, 4,000, class=cjk)`; cross-class 20% shrink refused |
| A6 | `input_tokens=0, total_tokens=100` | `None, None, coverage=partial`; no dollar cost |
| A7 | two `proj` checkouts merged into one row (`sessions=2`) | two rows, each `sessions=1`, each with `path` |
| A8 | future-stamped cache served `{"proj": 5}` | ignored (`{}`) |

## Calibration table behind `tokens.py` (`CALIBRATION_VERSION = "hb-1"`)

Tokens per character by content class: `ascii-text` 0.25 (bounds 0.18-0.42), `cjk` 1.20 (0.60-2.00), `mixed` 0.45
(0.18-2.00). These bracket published tokenizer behaviour per class; they are **estimates**, not measurements on
this machine, and the CJK point estimate is known to run low (2,000 CJK characters estimate at 500 while real
counts run 2,000-3,000). The interval is what the gate uses across classes. Replacing this table with measured
per-model calibration, or with an exact tokenizer when one is installed, is Phase B follow-up work.

## What a session-level benchmark needs (not yet built)

The objective is tokens per successful task, end to end, with quality held. That needs, per run: the task prompt,
the host and model, the number of model calls, the provider's per-request usage (fresh, cache read/write, output,
reasoning), the HookBrake decisions, and a task outcome grade. None of that exists yet; `usage.py` can hold the
numbers and the host surfaces in the implementation register can supply them. Until it exists, no session-level
saving may be claimed.

## Tokenizer calibration, corpus-scale (fifth directive, section 2)

Measured with `tools/calibrate_tokenizer_error.py --model gpt-4o` on the committed tree. Identity:
`tiktoken` 0.14.0, encoding `o200k_base`, model mapping `gpt-4o`, local payload counts. These are **payload
measurements against one OpenAI encoding**, not provider session savings, and they say nothing about Claude or Gemini.

| Set | n | signed mean | mean abs | median abs | p90 | p99 | worst |
| --- | --- | --- | --- | --- | --- | --- | --- |
| all | 170 | +4.7 | 44.6 | 25.0 | 111.0 | 247.0 | 351.0 (`punct-heavy`) |
| held-out | 30 | +17.9 | 56.1 | 26.0 | 131.0 | 351.0 | 351.0 (`punct-heavy`) |

Worst classes by mean absolute error (all samples): `punctuation_heavy` 166.2 (+194%), `minified_source` 128.2
(+61%), `indic` 116.8 (+100%), `mixed_tool_response` 90.2 (-18%), `terminal_output` 86.4 (-25%), `python` 84.8
(+24%), `cjk` 91.2 (+77%). Candidate comparison: n=15, signed mean +82.3, mean absolute 82.3, worst 427.0
(`json-minify`), 0 sign flips, 67% direction agreement, 100% on the held-out side (n=5).

The earlier 16-sample experiment (median absolute 14.6%, worst 89.5%) is superseded by this table and kept in git
history only.

## Stage 1 probe is not a benchmark number

The authorised probe of 17 December (`797b12d`) recorded one session's usage (9,890 in / 27 out / 25 thinking, 1 turn,
1.38 s) while answering whether the host surfaces our MCP server's tools. That number is not a measurement of HookBrake
and must not enter any average, comparison or savings figure: the session made no tool call, so nothing about the
product was exercised. Its result belongs to the implementation register (delivery) and the unresolved-risk register
(the lazy-dispatch question), not here. The registers' existing rule stands unchanged: no provider-level saving exists
for any arm.
