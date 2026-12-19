# W1 canary: the rewrite fires and the wrapper runs, and the shrink guard cannot hold on this task

Two authorised runs, 16 Dec 2026 14:06 IST, Codex CLI 0.177.4, task `small-decisive-error`.

## What the two runs show

| arm | command the host ran | model-visible output | chars | solved |
| --- | --- | --- | --- | --- |
| native | `/bin/bash -lc 'bash task.sh'` | `=== test session starts === ... = 1 failed, 9 passed in 0.20s =` | 134 | yes |
| path A | `/bin/bash -lc "'/home/sandbox/venv-arm/bin/python' -c '...from hookbrake.cli import main...' wrap --..."` | byte-identical | 134 | yes |

**The route works.** The PreToolUse hook rewrote the agent's `bash task.sh` into a `hookbrake wrap` invocation before it
ran, the wrapper executed the command, and the model received the wrapper's output. `wrapper_ran` holds on the wrapped
arm and fails on the native arm, which is what it is for.

**`output_shrank` does not hold, and it must not.** The task is `small-decisive-error`: 134 characters, a negative
control whose whole purpose is that a compressor leaves it alone. The wrapper correctly changed nothing. A canary on
this task therefore cannot demonstrate a shrink, and by the rule I was given - invalid unless both guards hold - **this
canary is invalid as evidence of a saving**.

That is a defect in the canary's design, not in the route: the guard and the task were chosen so that they cannot both
be satisfied.

## Tokens and allowance

| run | input | output | total |
| --- | --- | --- | --- |
| first native attempt (void, see below) | 24,561 | 130 | 24,691 |
| native | 24,287 | 79 | 24,366 |
| path A wrapped | 24,298 | 79 | 24,377 |

Allowance, read before and after: **5-hour window 24% before, 24% after; weekly 50% before, 50% after.** The meter
reports whole percent, and one run at ~24,000 tokens is about 0.3 of a percentage point against a window that measures
around 7.3M tokens, so a single run cannot be resolved by it. The tokens-per-point measurement needs a batch, not a run.

## What looked wrong

The first native attempt was void: the prompt carried the task's command inline, its quoting broke in `bash -lc`, the
agent reported a syntax error and ran nothing. The fix was to write the command to `task.sh` and ask for `bash
task.sh`, which is also the more honest instrument - the quoting of a task is not the variable under test. Cost of that
mistake: 24,691 tokens.

## The finding, and what I would do next

Path A is real and cheap. The canary's task was wrong: a shrink guard needs a task whose output is large enough to be
worth compacting, and the three controls belong in the comparison as controls rather than as the canary. If W1 is
re-run, it should be `explore-build-log` (25,521 characters) with native against path A, keeping
`small-decisive-error` in W2 as the control that must not move.

Nothing further was run. W2 is not started.
