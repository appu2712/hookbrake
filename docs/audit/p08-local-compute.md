# P08: the local query engine, and exactly what a live host would have to measure

The supervisor's condition for this phase: P08's benefit is an avoided round trip, which only exists on a live host, so
build what the mechanism needs, prove what can be proven offline, and state precisely what measurement would settle it.

## What is built (`src/hookbrake/localquery.py`, `hookbrake query`)

A typed, whitelisted query engine over text that is already local. Nine operations, a closed set, no `eval`, no shell, no
SQL, no operation chosen by a caller string that reaches anything but a lookup table:

| Operation | Answer |
| --- | --- |
| `failed_test_ids` | the failing identities pytest prints, first-seen order, deduplicated |
| `failure_count_by_file` | counts grouped by the file each identity names |
| `expected_actual` | `E Expected:`/`E Actual:` pairs and `E assert a == b`, with a null where the original carried no value |
| `diagnostics_by_file` | severity counts per file, from lines carrying both a location and a severity word |
| `first_last_occurrence` | count and first/last line of a literal |
| `distinct_values` | distinct `key=` values in first-seen order, reported literally |
| `json_group_count` | group counts over an array of objects, with absent keys and nulls counted separately |
| `compare_sets` | exact line-set difference and intersection |
| `text_count` | literal per-line count |

Every answer is an `Answer` with the requested fact, `total` (or `None` for unknown, never zero), `complete`, per-item
provenance including the input's character count, and a note. A refusal is an `Answer` with `ok=False` and a reason,
never an exception and never an empty answer standing in for "I could not".

`hookbrake query --file PATH --op OP` and `--artifact hb-...` are the operator surface over the same functions.

## What is proven offline, and what it is worth

Sixteen tests in `tests/test_localquery.py`. Every aggregate is recomputed independently in the test - a second, naive
computation over the same text - because an aggregate that is wrong the same way twice would pass a test that compares
the engine to itself. Covered: failed ids, counts by file, expected/actual pairs, diagnostics by file, first/last
occurrence, distinct values including an empty and a placeholder, JSON group counts with missing keys, set comparison,
literal counts, unknown operation refused at construction, missing argument refused, oversized pattern refused, an
injection string treated as data, a limit outside the bound refused, a bounded result reporting `complete=False` with
its total, and the CLI answering the same question.

Two engine bugs the tests found: an explicit `limit=0` was silently replaced by the default (a falsy-zero bug that would
have returned 200 rows when the caller asked for none), and pytest's own location line says `Failed`, which a
case-sensitive severity match dropped.

What this proves: the answers are correct and the contracts are narrow. What it does not prove: that any of it saves a
round trip. That number does not exist offline, and no character figure here is a token figure.

## The measurement a live host would have to make

**Which host.** Codex CLI. It is the only provider in this environment with working credentials and allowance, its hook
contract is already supported by `hookbrake install --codex`, and it reports its own per-run token usage, which is the
only honest source for the endpoint. Claude Code would be the better second host (its hook contract is the most
complete) and it is blocked on credentials.

**Call shape.** One non-interactive Codex run per task, no human in the loop, no retries:

- Task set: the existing `src/hookbrake/bench_tasks.py` tasks, filtered to the ones whose success criterion needs the
  agent to read tool output - the categories where a local answer could replace a follow-up call. Negative controls
  included, because a task where nothing is avoided must show zero cost rather than a fabricated saving.
- Two arms: baseline (HookBrake disabled, passthrough) and treatment (HookBrake on, query engine available). Same
  prompts, same fixtures, same working tree, same machine.
- Repetitions: three per task per arm, so a difference smaller than run-to-run noise is visible as such rather than
  reported as a result.
- Size: about twelve tasks x two arms x three repetitions = 72 provider runs.

**What it would cost in allowance.** Unknown until measured, and that is the point of the harness. The estimate to plan
against, clearly labelled as an estimate: the bench tasks are small repository tasks, so roughly 8k-20k input tokens and
2k-4k output tokens per run, which puts the whole run at roughly 0.6M-1.7M provider tokens. The supervisor should treat
that as the order of magnitude to approve, not as a quote. A pilot of two tasks (12 runs) would sharpen the estimate
before the full set is spent.

**The number that settles it.** Provider-reported total tokens per successfully completed task, treatment against
baseline, with tool calls per task and success rate alongside. The gate, stated before the run:

1. success rate does not fall;
2. tool calls per task fall by at least one on the tasks where the engine is used, with the delta outside run-to-run
   noise across the three repetitions;
3. tokens per successful task fall by more than the schema and answer overhead, and the interval excludes zero.

If (2) is zero the mechanism has not avoided a round trip and P08 is refused, whatever the character counts say. If (2)
is positive but (3) is not, the engine costs more context than the calls it saves and it is refused too - that is the
outcome the schema-overhead clause exists to catch.

## Gate status

Offline: correct local tools with narrow contracts, no change to native command semantics (nothing about `cat`, `rg`,
`sed` or `git` changed), bounded and secure execution, answers independently graded. **Met.**

Live: "measure actual calls and schema/recovery overhead in live ablation before adopting automated recommendations."
**BLOCKED** - no host reachable, so no recommendation is enabled and no number is claimed.

## Suite

    collected 1828  =  622 + 690 + 516        (chunks, reconciled against the whole-suite collection)
    results   1826 passed, 2 skipped, 5357 subtests
