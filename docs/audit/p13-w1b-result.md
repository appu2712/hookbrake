# W1 re-run on a task that can shrink: the wrapper route works, and one pair is not a saving

Two authorised runs, 16 Dec 2026 14:07 IST, Codex CLI 0.177.4, task `explore-build-log`.

## The two outputs

| arm | command the host ran | model-visible output | chars | solved |
| --- | --- | --- | --- | --- |
| native | `/bin/bash -lc 'bash task.sh'` | 400 `[build] compiling module_N.o` lines | 12,290 | yes |
| path A | `... hookbrake.cli ... wrap --session codex-hb-... --cmd-file /tmp/w1b/...` | the same run, compacted, ending `[hookbrake: compacted 12,290 -> 2,419 chars (-80.3%) \| retrieve full output: hookbrake retrieve hb-ae497e2226ca \| recover: hookbrake artifact ae497e2226ca]` | 2,419 | yes |

Guards, on the wrapped arm: `wrapper_ran` holds (the cmd-file the wrapper read contained the task command),
`output_shrank` holds (12,290 to 2,419, -80.3%), `arms_differ` holds. Both runs solved the task and both described 400
compilation messages.

Tokens: native 27,845 in + 81 out = 27,926; path A 24,973 + 75 = 25,048. **2,878 fewer, 10.3%.**
Allowance before and after: 5-hour 24% / 24%, weekly 50% / 50% - still below the meter's resolution.

## Is this the first evidence of a saving?

**It is the first evidence that the mechanism works end to end, and it is not yet evidence of a saving.** The distinction
matters and I am not going to blur it:

- What it shows: on this host, a command can be routed through the wrapper automatically, the model receives 80% fewer
  characters, the recovery route is in the text it receives, and the task is still solved. That is the product's central
  claim demonstrated on a live host for the first time.
- What it does not show: that the smaller payload reduces provider tokens reliably. n=1 per arm, no repeats, and the
  10.3% difference sits inside the run-to-run variance stage 1 measured on the same tasks (49,677 to 162,365 tokens for
  one task). A single pair cannot separate the effect from that noise.

The honest sentence for a README today: *the wrapper cuts what the model reads by 80% on a large build log, and the task
still solves; whether that becomes a token saving needs the paired comparison.* W2 is that comparison.

## A guard that had to be fixed before it could pass

The first application of the guards failed both arms for the wrong reasons: native ran the task twice (the second run
produced the output, the first produced nothing) and was called ambiguous, and the wrapped arm was called "not the
task" because the wrapper hides the original command inside its `--cmd-file`. Both were defects in the guard, not in
the runs. `task_output` and `wrapper_ran` now read the `--cmd-file` the wrapper was given and treat the run as the
task's when that file holds the task command; a wrap invocation whose file cannot be read proves nothing. Tests updated,
16 rows.
