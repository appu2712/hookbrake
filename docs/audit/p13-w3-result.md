# W3: the stratified five-pair comparison - the interval excludes zero, on two tasks

Run 16 Dec 2026, 14:55-14:59 IST, Codex CLI 0.177.4, commit `1c246ff` (the wrapper with the path B state-store defect
fixed, so the runs sit on a build without a known product defect). Two tasks where compaction fires, native against path
A, five pairs each: **20 runs, 533,103 provider tokens** of the 700,000 cap. No void runs, no retries.

The three negative controls are not in this set. They did their job in W2 and are not part of the stratified question.

## The result

| task | native tokens (mean of 5) | wrapped tokens (mean of 5) | paired delta | % | 95% CI on the delta |
| --- | --- | --- | --- | --- | --- |
| `explore-build-log` | 28,027 | 25,146 | 2,881 | **10.3%** | [2,861, 2,902] |
| `debug-large-test-log` | 28,614 | 24,834 | 3,780 | **13.2%** | [3,466, 4,093] |
| **pooled, 10 pairs** | **28,320** | **24,990** | **3,330** | **11.8%** | **[2,971, 3,690]** |

Per-task intervals are t-based with df = 4; the pooled interval has df = 9. **The pooled interval excludes zero**, and so
does each task's interval on its own. On these two tasks, in this configuration, routing the command through the wrapper
costs fewer provider tokens than not routing it.

Raw runs, so nothing above has to be taken on trust:

- `explore-build-log` native 28010, 28038, 28050, 28030, 28007 - wrapped 25143, 25144, 25148, 25149, 25144
- `debug-large-test-log` native 28681, 28615, 28618, 28576, 28579 - wrapped 24587, 24991, 24604, 24986, 25003

Characters the model read: `explore-build-log` 12,290 to 2,419; `debug-large-test-log` 25,672 to 12,778.

## What this interval does and does not cover

It is an interval on **run-to-run repeatability on these two tasks**, and it is narrow because the runs are close to
deterministic: same prompt, same fixture, same host build. On `explore-build-log` the five native runs span 43 tokens and
the five wrapped runs span 6, which is why the per-task interval is 40 tokens wide. That is honest and it is also the
limit of the claim: the interval says nothing about other tasks, other repositories, other languages, or a different
model. Generalising past these two tasks is what W2's pooled figure refused to do and what this set does not attempt.

The two tasks are not independent samples of "a task where compaction fires". They are the two such tasks this programme
has, and both are log-shaped. A claim about log-shaped output on this host is supported. A claim about tool output in
general is not.

## Guards

| guard | result |
| --- | --- |
| `solved`, every run | 20 of 20 |
| `wrapper_ran` on the wrapped arm | 10 of 10 true |
| `wrapper_ran` on the native arm | 10 of 10 false (the guard doing its job) |
| arms differ, output characters | yes on both tasks: 12,290 vs 2,419 and 25,672 vs 12,778 |
| selection | task output selected by its own command, wrapped or not, on every run |

## The meter, and the exchange rate it gives

Allowance read immediately before the set: 5-hour 33%, weekly 51%. Immediately after: 5-hour 39%, weekly 52%. So
533,103 provider tokens moved the five-hour window 6 points: **about 89,000 tokens per percentage point**.

That number is coarse by construction. The meter reports whole percent, so a 6-point move carries roughly +/-8% of
uncertainty and a 1-point reading would carry +/-50%. It also disagrees with W2's figure of about 135,000 per point
(939,339 tokens over 8 points), and the two cannot both be right at that precision. What can be said: the exchange rate
on this plan is on the order of **0.9 to 1.4 hundred thousand provider tokens per percentage point of the five-hour
window**, and measuring it better needs a batch large enough that the whole-percent rounding stops dominating. It is not
a currency figure and should not be read as one.

## Cost

533,103 provider tokens, 10 pairs, no voids. That is 76% of the 700,000 cap and 6 points of the five-hour window.

## Verdict

**This is a saving claim, scoped to what was measured:** on `explore-build-log` and `debug-large-test-log`, on Codex CLI
0.177.4 with the hook rewriting the command to the wrapper, ten paired runs give 3,330 fewer provider tokens per pair,
11.8%, with a 95% interval of 2,971 to 3,690 that excludes zero, every task solved in both arms, and the mechanism guard
holding on every wrapped run.

What it is not: a claim about tasks other than these two, about hosts other than Codex, or about the manual path B route.
Path B now runs - the state-store defect is fixed in `1c246ff` - but it has not been measured.
