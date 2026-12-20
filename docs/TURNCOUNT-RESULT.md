# Turn-count stage: did removing the rewrite bring the turns down?

Four comparison sessions, 18 December 2026 06:55-06:56, frozen at build `5f83ab4` (the current HEAD), model
`gemini-4-hydrogen-high` pinned by argument, cap 900,000, no retry. Ledger `~/hb-adaptive/run4/compare.db`, attempts 3
to 6, all `correct`.

**Result: the turns are still higher, and the stage's premise did not hold.** The hookbrake arm is above native in both
pairs. The stage was built to ask "is the notice gone, and are the turns still higher?", and the first half is false:
the notice is still there, reduced from 7/6/5 occurrences to 5/4. So this is not the stage's clean fail condition; it
is a measurement of a comparison that still carries the notice. The correction section below records how the first
version of this document got that wrong.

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

## The notice check: corrected

**This section was wrong when first written, and the correction is the important part of the stage.** The original
check grepped for "changed argument", "arguments were changed", "rewrote" and "hookbrake wrap", and reported zero. The
actual notice reads:

    A pre-tool hook changed the arguments of this tool call before it ran. Changed: CommandLine.

so the check missed it. Counted with the real text:

| Run | Session | Arm | Notices |
| --- | --- | --- | ---: |
| run3 (pre-fix) | compare attempt 4 | hookbrake | 7 |
| run3 | compare attempt 6 | hookbrake | 6 |
| run3 | compare attempt 8 | hookbrake | 5 |
| run4 (post-fix) | compare attempt 4 | hookbrake | 5 |
| run4 | compare attempt 6 | hookbrake | 4 |

Native sessions: zero in both runs, as expected. So the rewrite removal reduced the notice count (7 to 5, 6 to 4) and
did **not** remove the notice. The hookbrake arm's installed `.agents/hooks.json` is a `PreToolUse` hook on
`run_command`, `write_file` and `edit_file` that runs `hookbrake hook --harness antigravity`, and that path still
rewrites the command line and still announces it.

**Consequence for this stage: its premise was not met.** It was built to ask "is the notice gone, and are the turns
still higher?", and the answer to the first half is no. The turn counts below are real measurements, but they are
measurements of a comparison that still carries the notice, so they do not test what the stage intended. The earlier
statement that the notice was gone is withdrawn.

## What this means

With the correction above, the stage reads differently from the first report: the rewrite was reduced, not removed, so
the hookbrake arm in these four sessions still paid a notice cost on every `run_command`. The turn gap (+4 and +1) is
therefore consistent with the notice still being the mechanism, and this stage cannot separate "the notice" from
"compaction" because both were present.

What is established: the notice count fell from 7/6/5 to 5/4, and the turns are still above native in both pairs. What
is not established: that compaction costs turns, that the notice is the remaining cause, or any effect size. Settling
it needs a build where the notice is genuinely absent (or an arm with compaction disabled), which is engineering before
it is measurement.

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
