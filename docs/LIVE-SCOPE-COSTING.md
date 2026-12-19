# Live adaptive measurement — costed scope, before any call

Prepared 17 December 2026. Nothing has been run. This document is the request for quota, not a report.

## 1. Host and model

**Antigravity**, the signed-in session on the Google AI Pro trial. It is the only host with a per-attempt usage stream
that reports input, output, thinking and cache-read tokens separately, which is what makes a paired comparison
auditable.

**Model:** whatever the signed-in session is pinned to. I will not guess an id and write it into a frozen plan: the
first canary attempt reports the model in its stream, and the plan is frozen with that exact id before any comparison
attempt. If the id cannot be read that way, the run stops after the canary and I ask.

## 2. What can be measured today

| Task | State | Measurable |
| --- | --- | --- |
| T1 masked-second-defect | built, tests pass | yes |
| T2 measure-then-change | built, tests pass | yes |
| T3 misleading-upstream-log | built, tests pass | yes |
| T4 recovery-from-failure | specification only | **no — not built** |

**Recommendation: drop T4 from this run.** Measuring a task whose fixture does not exist yet would mean writing it under
time pressure and getting a weaker fixture. It can join a later run at marginal cost.

So the design is **three tasks**, two arms (`native`, `hookbrake`), paired by task.

## 3. Sizes

Every "run" is one host session on one task in one arm. Each pair is one native run and one HookBrake run of the same
task, same host, same model, same settings.

| Option | Pairs per task | Comparison runs | Canary runs | **Total invocations** |
| --- | --- | --- | --- | --- |
| Cheapest falsification (T1 only) | 3 | 6 | 2 | **8** |
| **Minimum for a claim** (T1–T3) | 3 | 18 | 2 | **20** |
| Full (T1–T3) | 5 | 30 | 2 | **32** |

The two canary runs are the negative and positive canary the ledger already requires; they are not optional and they
count against the cap.

## 4. Token estimate, from comparable prior runs

From this programme's own records, not from a guess:

- Antigravity, single turn, canary: 13,361 in / 118 out / 73 thinking / 8,797 cache read = **13,479 total**.
- Antigravity, other single-turn attempts: **11,172 – 13,812 total**.
- Codex, multi-step task runs: **22,950 – 35,724 total per run**.

These tasks are multi-step: a failing suite run, a fix, a re-run; or a measure, a change, a re-measure. Three to five
turns per run at Antigravity's ~12k per turn, cross-checked against the Codex multi-step band, gives:

| | Tokens per run | Total, minimum (20 runs) | Total, full (32 runs) |
| --- | --- | --- | --- |
| Low | 25,000 | 500,000 | 800,000 |
| **Central** | **45,000** | **900,000** | **1,440,000** |
| High | 70,000 | 1,400,000 | 2,240,000 |

## 5. Cost

**Under the AI Pro trial the marginal money cost is zero**: the plan is a subscription with a weekly allowance, and what
a run consumes is quota, not dollars. That is the number that matters here, and it is 0.9M–1.4M tokens of the weekly
allowance at the central estimate.

At list rates, for comparison only, using the published Gemini 4 Carbon rates ($4.00 per 1M input, $20.00 per 1M output,
thinking billed as output):

| | Per run | Minimum run | Full run |
| --- | --- | --- | --- |
| Input-heavy mix (90/10) | $0.26 | **$5.20** | **$8.30** |

The exact figure depends on the model the session is pinned to and on how much of the input hits cache; the canary will
report both.

## 6. The smallest run that could still produce a claim

**9 pairs (18 comparison runs + 2 canary = 20 invocations)** — three pairs per task, pooled across T1–T3.

What that can do: a paired comparison on nine differences, with a sign test or a paired t-test, can exclude a ratio of
1.0 **only if the effect is large and consistent** — roughly a 25% or bigger difference in the same direction on most
tasks. If HookBrake wins by 5%, this run cannot distinguish that from noise.

What it cannot tell us, stated plainly:

- nothing about any single task's effect (three pairs per task is not a per-task estimate);
- nothing about a small or moderate effect;
- nothing about generalisation beyond these three tasks, which were written by us;
- nothing about the mediated-surface hypothesis, which needs a different host configuration;
- provider request counts remain unknown, because the host does not report them.

## 7. What I expect, honestly

**The prior is against a win, and I would not spend the quota expecting one.**

- Long multi-step tasks in this programme came out **1.20–1.35x worse**; the 13 December real-repo Codex run was
  **1.18x worse**; the 9 December Antigravity head-to-head showed **no saving**.
- HookBrake's demonstrated lever is compacting large tool output. The three adaptive tasks were designed for adaptive
  decisions, and their outputs are **small**: a failing pytest summary, one measurement line, a two-line pipeline log.
  There is little for compaction to remove.
- The added machinery (hook invocation, notices) has a non-zero cost, so a small regression is a realistic outcome.

Where a win is most plausible is **T1**, and only if the suite output on a re-run is large enough to compact, and only
if the HookBrake arm's re-run output is what the model reads. If I had to bet the quota on one task, it would be T1
alone: **8 invocations, roughly 360,000 tokens**, and a result that speaks only to that task.

**My recommendation to the supervisor:** either authorise the T1-only falsification run at 8 invocations, or the
20-invocation minimum if he wants a pooled claim across three tasks. Do not authorise the 32-invocation full design
before the minimum has been run; if the minimum shows the effect is absent, the full design would only buy a tighter
estimate of a null.

## 8. Gates that will apply

Every live attempt goes through `hookbrake.pilot.Ledger.dispatch` with a frozen plan naming host, model, build, protocol
SHA, experiment class (`adoption`), the exact attempt order including the two canaries, and the token cap. No transport
is reached without a durable reservation; a drifted protocol revision, attempt number, task, arm, kind or experiment is
refused before the callback; a stop persists and blocks every later attempt. The native arm is a real agent with its
full toolset in the same host — no scripted stand-in, and no fixture that already contains the answer.
