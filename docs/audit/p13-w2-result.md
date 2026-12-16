# W2: the controls held, the effect is real on the two large tasks, and the paired estimate is not yet a saving claim

Run 16 Dec 2026, 14:47-14:53 IST, Codex CLI 0.177.4. Five tasks, native against path A (hook rewrite to the wrapper),
two repeats each: **20 valid runs, 306,481 tokens native and 294,624 wrapped**. Path B was authorised and could not be
run; the reason is below and it is a product-level finding.

## Headline first: the three negative controls did not move

| control | native chars | wrapped chars | native tokens (mean) | wrapped tokens (mean) |
| --- | --- | --- | --- | --- |
| `short-output` | 3 | 3 | 24,396 | 24,389 |
| `small-decisive-error` | 134 | 134 | 24,594 | 24,626 |
| `full-output-required` | 3,447 | 3,447 | 24,625 | 24,630 |

Byte-identical output in all three, and token differences of +7, -32 and -4 - noise. Nothing a reader needs was lost,
so the result is not void.

## Where the effect lives

| task | native tokens | wrapped tokens | delta | % |
| --- | --- | --- | --- | --- |
| `short-output` | 24,396 | 24,389 | 7 | 0.0% |
| `small-decisive-error` | 24,594 | 24,626 | -32 | -0.1% |
| `full-output-required` | 24,625 | 24,630 | -4 | -0.0% |
| `explore-build-log` | 27,338 | 25,149 | 2,189 | **8.0%** |
| `debug-large-test-log` | 27,892 | 24,129 | 3,762 | **13.5%** |

Character counts where the wrapper fired: 12,290 to 2,419 and 25,672 to 12,778. Every run solved its task in both arms,
12 of 12 each. `wrapper_ran` held on every wrapped run and failed on every native run, which is the guard doing its job.

## The paired number, with its interval

Per-task paired mean difference: **1,184 tokens, 95% CI [-960, 3,329]** (n = 5 tasks, sd 1,727). The interval crosses
zero, so **the overall paired comparison does not establish a saving.** That is not a hedge, it is what five tasks with
three deliberately unaffected controls can support: two tasks carry the whole effect and three carry none by design,
so the pooled mean is diluted by construction.

The stratified reading is the useful one: on the two tasks where compaction fires, the reduction is **8.0% and 13.5% of
session tokens**. A claim about that needs repeats on those two tasks, not more tasks.

## What it cost, and the meter

Valid set: 648,699 tokens. Void work: 436,000 (path B attempts and one harness misconfiguration), so about 1.08M of the
1.2M cap. Allowance moved from 25% to 33% of the five-hour window across the whole stage, which is the first
tokens-per-point figure this programme has: **about 135,000 tokens per percentage point** on this plan, from a batch
rather than a single run.

## Path B could not run, and why that matters

Path B is the manual form - the agent types `hookbrake wrap -- bash task.sh` itself. It failed every time with the
agent reporting: *"Hookbrake failed to open its state database."* That is the wrapper CLI failing when the agent invokes
it inside the host's sandbox, not a quoting problem: the same wrapper, invoked by the hook in path A, works. It is worth
knowing before recommending path B to anyone as the "no installation" option, because on this host it does not run.

## Verdict

**Not yet a saving claim.** It is the first paired live measurement with the controls holding, and the first evidence
that the effect is real where compaction applies: 8.0% and 13.5% fewer provider tokens on the two large tasks, with the
model still solving them. The claim needs repeats on those two tasks; five more pairs would cost about 500,000 tokens.

## What looked wrong

- Path B's state-database failure above.
- An earlier W2 attempt (void, kept) ran the installed hook with `/usr/bin/python3` instead of the venv interpreter, so
  the hook could not import HookBrake and Codex silently ran the unwrapped command. The arm looked native. That is the
  same class of defect as stage 2's, and it is why `wrapper_ran` is a guard and not an assumption.
- None of the void sets is in any average above.
