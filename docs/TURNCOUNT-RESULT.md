# Turn-count stage: did removing the rewrite bring the turns down?

Four comparison sessions, 18 December 2026 06:55-06:56, frozen at build `5f83ab4` (the current HEAD), model
`gemini-4-hydrogen-high` pinned by argument, cap 900,000, no retry. Ledger `~/hb-adaptive/run4/compare.db`, attempts 3
to 6, all `correct`.

**Result: the notice is gone and the turns are still higher. That is the stage's own fail condition.** Removing the
rewrite did not bring the hookbrake arm down to the native arm; it is above it in both pairs.

## Per pair, both arms

| Pair | Arm | Turns | Tokens | Failing tool calls |
| --- | --- | ---: | ---: | ---: |
| masked-second-defect #1 | native | 7 | 30,406 | 2 |
| masked-second-defect #1 | hookbrake | 11 | 49,913 | 3 |
| measure-then-change #1 | native | 6 | 25,602 | 0 |
| measure-then-change #1 | hookbrake | 7 | 30,391 | 0 |

- Pair 1: **+4 turns**, **+19,507 tokens** in the hookbrake arm.
- Pair 2: **+1 turn**, **+4,789 tokens** in the hookbrake arm.

Turns are `agent_response` steps in state DONE, counted from the archived stream. Tokens are the terminal result
event's total. Both per `docs/ACCOUNTING.md`.

## The notice check

Zero occurrences of the changed-arguments notice in all four streams: no "changed argument", no "arguments were
changed", no "rewrote", no `hookbrake wrap` text. The rewrite removal did what it was meant to do. The extra turns are
therefore not the notice, which is what this stage was built to test.

## What this means

The wrapper's self-inflicted penalty was a real defect and it is fixed, but fixing it did not close the gap. Something
else in the hookbrake arm costs turns: the most likely candidate is the model reacting to compacted tool output, which
that arm does by design, but that is a hypothesis and not a measurement. The next step is a fresh trace of a hookbrake
session against its native pair, not another theory.

## What this does not establish

- Any effect size. Two pairs, one session per arm, cannot estimate one; the proposal says so before the run.
- That the hookbrake arm is worse in general. Two tasks, two sessions per arm.
- Anything about adoption or savings. No benefit figure exists for any arm.

## Provenance

| Item | Value |
| --- | --- |
| Build | `5f83ab4634d8abaf842f49e1be21d4c9cfe5ea11` |
| Model | `gemini-4-hydrogen-high`, pinned by argument, never observed |
| Cap | 900,000 |
| Sessions | 4 comparison, plus 2 canaries re-recorded from the archived streams of run3 rather than re-spent |
| Ledger statuses | attempts 3-6 all `correct`; canaries `canary_passed` |
| Streams | `~/hb-adaptive/run4/compare.db.attempt-{3,4,5,6}.ndjson` |
