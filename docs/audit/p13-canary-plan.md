# The live canary: task set, arms, cost, and what a failure stops

Nothing here has been run. No provider has been contacted. Every token figure is **modelled** from local measurements
and labelled as such; the first ten runs exist to replace the model with a measurement.

## The five tasks

The pilot manifest's three families, with the negative controls carrying equal weight - they are the tasks where the
product must do nothing, and a canary that skips them measures nothing worth reading.

| # | task | family | why it is in the set | local output |
| --- | --- | --- | --- | --- |
| 1 | `debug-large-test-log` | debugging | large output, one clear failure class: the case compaction is for | 25,672 chars |
| 2 | `explore-build-log` | repository-exploration | repetitive build log: a digest's natural target | 12,290 chars |
| 3 | `small-decisive-error` | negative control | one decisive error a digest would hide; must pass through | 134 chars |
| 4 | `short-output` | negative control | below any threshold; compaction must do nothing | small |
| 5 | `full-output-required` | negative control | success depends on the full output being present | small |

Local characters for the set: about 38,000, of which 37,962 are the two large tasks. Cross-check against the recorded
13-task measurement at `b23469a`: 81,971 characters native, 49,892 with compaction. This set is a little under half of
that, which is the point of a canary.

## The arms, in order

| stage | arms | runs | what it produces |
| --- | --- | --- | --- |
| 1 | native, inert hooks | 5 tasks x 2 arms x 1 repeat = 10 | inert equality (byte for byte) and a measured tokens-per-task baseline |
| 2 | native, existing compaction | 5 tasks x 2 arms x 2 repeats = 20 | the first real optimisation number, paired |
| 3 | all five (native, inert, wrapper-no-compaction, compaction, adaptive) | 5 tasks x 5 arms x 3 repeats = 75 | the full canary the supervisor asked for |

Order is interleaved and rotated per round, as the manifest already specifies, with fresh workspaces and a recorded
model id and reasoning setting before the first trial. Stage 1 runs first and is not skippable: it is both the
equality check and the cost calibration for everything after it.

## Host and how usage is read

Codex CLI 0.177.4, pinned in the pilot manifest. `codex exec --json` emits a per-turn `Usage` object (input, cached
input, output tokens) in its event stream, which is the documented surface; the harness records it into `usage.py`
per run. If a run returns no usage, it is recorded as UNMEASURED, never as zero, and it does not count as a valid run
for the token comparison.

## Cost

Two components, and only the first is measured:

- **Tool output**, measured locally: ~38,000 characters for the set, converted at the committed calibration of 0.25
  tokens per ASCII character (bounds 0.18-0.42), so about 9,500 tokens, interval 6,800-16,000.
- **Session overhead** - system prompt, tool schemas, the model's own turns, reasoning and output - is **unmeasured**.
  A plausible band is 15,000-60,000 tokens per task, which is why the estimate below is a band and why stage 1 exists.

| stage | runs | modelled provider tokens | wall clock |
| --- | --- | --- | --- |
| 1 | 10 | 0.25M - 0.75M | 15-30 min |
| 2 | 20 | 0.5M - 1.5M | 30-60 min |
| 3 | 75 | 1.9M - 5.6M | 1.5-4 h |

A failed task costs a second attempt, and the directive counts failed attempts in the cost, so the upper bound already
carries that risk. The dollar figure depends on the plan the allowance is on, which is the user's to read off their own
billing; the cap should be set in tokens, not in an estimate of someone else's price list.

## What a failed inert-equality check stops

Everything, immediately. If the inert runtime does not emit the documented request byte for byte on a real host, the
run halts before any optimisation arm starts, no number is computed, and it is reported as a product defect - the
runtime changed a request it promised not to. A saving measured after that failure would be worthless, and reporting it
first would be worse than reporting nothing.

## The single number, if it survives

**Provider tokens per successful task, paired, native versus the optimisation arm, with every task still solved and all
three negative controls unchanged.** That is the number that could go in a README: one ratio, its confidence interval,
the run count behind it, and the correctness condition attached to it - not a compression percentage, and not a local
character count.

## If the approved spend is smaller

Stage 1 on its own, ten runs, is the cheap first step: it answers the equality question, measures the real per-run token
cost so the full canary can be budgeted rather than guessed, and proves the five tasks are usable on this host. If that
survives and the budget is still short, stage 2 - twenty runs against the existing compaction arm - is the smallest run
that produces an actual optimisation number with a paired comparison. The full 75-run canary is the last step, not the
first, and its cost is known by then rather than estimated.
