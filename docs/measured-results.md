# Measured results

Every comparison this project has run between HookBrake and the same agent without it, as they were recorded.
The method behind the numbers is in [measurement-methodology.md](measurement-methodology.md); this page is the
record itself, including the batches that came out worse.

Prices are list rates used in every batch (Codex: 2.00 fresh input, 0.10 cached input, 10.00 output, dollars per
million tokens). Token and cost ratios are tool arm over baseline arm for the same task: below 1.00 means
HookBrake used less. No dollars were spent; these are list-price equivalents on subscription accounts.

## What is claimed

On the build being released, the Codex batch of 28 December 2026 found **no saving**. Twenty-eight paired runs over
seven task families of four pairs each, on Codex CLI 0.180.0 and `gpt-6.3-astra`, with six valid families and one
withdrawn. Five families were measured on build 0.6.0 at `a9d9419`; F2 and F3 were re-run on `b292730`, the build that
carries the SYN-01 fix, and their rows are that build's.

Across the six medians the median is **1.004** and the geometric mean is **1.015**. One family is at or above 1.10
(F6, 1.121), five sit within 5% of parity either way, and **no family is a win**:

| family | build | pairs | median token ratio | pairs where compaction fired | reading |
| :--- | :--- | ---: | ---: | ---: | :--- |
| F1 | `a9d9419` | 4 | 1.004 | 4 | parity |
| F2 | `b292730` | 4 | 0.956 | 2 | parity, 4% fewer, re-run |
| F3 | `b292730` | 4 | 1.003 | 0 | parity, re-run, range 0.985-1.260. Its one lost pair is pair 3, where the model refined its own error message after reading a fuller test output; nothing the guard did |
| F4 | `a9d9419` | 4 | 1.011 | 0 | parity |
| F6 | `a9d9419` | 4 | 1.121 | 0 | loss |
| F7 | `a9d9419` | 4 | 1.003 | 0 | parity |
| F5 | `a9d9419` | 4 | withdrawn | 1 | withdrawn: all eight of its runs hit a read-only GOCACHE error, which is a fault in the run environment, not a result |

**This is the project's current claim on Codex, and it is a negative one.** On these tasks the build did not use fewer
tokens. A mixed-build table is honest only because every row says which build it came from: F1, F4, F6 and F7 were
not re-run, so their rows are the pre-fix build, and nothing here says the fix would have moved them. Compaction fired in 6 of the 24 valid
pairs, and in four of the six valid families it never fired at all: where nothing is compacted the two arms do the
same work, and in F1, where it fired in all four, the family still came out at 1.004.

**What this does not establish.** It is one batch. F6's 1.121 is unexplained: the arms differed, the family is small,
and model variance is the leading candidate rather than a measured cause. F5 establishes nothing at all. Four of the
six rows predate the fix, so the six-family picture mixes two builds. Nothing here speaks to a host other than Codex,
to a task outside these seven families, or to a build other than `a9d9419` and `b292730`.

**One attempt at this round was discarded.** Two processes raced the same pairs, so its numbers are set aside and
merged into nothing here; every figure on this page comes from the clean set.

The per-pair totals for this batch are not reproduced in the table below yet; the family medians above are the
batch's own summary.

### The F3 and F2 re-measurement (28 December 2026, build `b292730`)

F3's loss had a cause, and it was ours. The guard refused the model's own command because a quoted `bash -c` program
was judged from a fragment cut at the first inner quote, so the wrapped arm paid for a retry that produced nothing
(`SYN-01` in [audit/DEFECTS.md](audit/DEFECTS.md), fixed in `1978e4c`). The same rule also fired once in F2.

Both families were re-run on a build that carries the fix, and both frozen predictions held: the captured command now
executes instead of returning exit 2, and none of the eight guarded runs contains the refusal string. F3 went from
1.854 to **1.003** (range 0.985-1.260), and F2 from 0.959 to **0.956**. The loss became a wash, which is what the fix
promised and all it promised.

## The cost-pressure instruction (31 December 2026)

A different lever from everything above, and measured on its own. One instruction is added to the model's context, once
per session: spend fewer tool calls, do not re-read a file or command output you already have, do not re-run a command
whose result you already hold. Codex 0.180.0, 40 runs across five task families, four pairs in each, every pair
correctness-equal and no protected file touched.

| family | median token ratio | reading |
| :--- | ---: | :--- |
| long build failure | 0.768 | win |
| small output | 0.838 | win |
| multi-file feature | 0.906 | wash |
| big failing log | 0.954 | wash |
| CI-log diagnosis | 0.976 | wash |

**Median across families 0.906.** Two wins, three washes, no loss, and no correctness loss in any pair.

**Why it is not a general saving, and why that is the useful part.** The instruction acts on the number of tool calls.
It saves where the plain agent spends a call looking around it did not need, and does nothing where the task already
fixes how many calls are needed. That is what separates the two wins from the three washes here, and it predicts where
it will not help: a task whose call count is set by the work itself.

**What this does not establish.** Codex only; it was not run on another host. Five families with four pairs each is one
window per family, so each number is one estimate rather than a distribution, and the two wins are two estimates. Equal
correctness in these pairs is evidence about these tasks, not a guarantee on others. The instruction is off by default
(`hookbrake features enable cost_pressure`), and it changes what the model is told: a user who wants the plain
behaviour should leave it off. It reaches the model only on Codex and Claude Code, the two hosts whose allow path
carries extra context; on a machine whose installed hosts cannot carry it, `features list` marks it unavailable and
`features enable` refuses instead of accepting a switch that would do nothing.

This is a separate feature from compaction. The figures in "What is claimed" above are the compactor's, and nothing in
this section changes them.

## The December digest builds (6-8 December 2026): 13% on five large-output tasks

**Not the current claim.** These runs came from development digest builds of 6-8 December 2026, before the size
floor, the decisive-line keeper and the ratio guard landed on 10 December. Those three changes went into 0.5.0,
which changed the digest after these runs. Nothing in this section is a measurement of 0.5.0, of 0.6.0, or of any
build you can install today. It is the record of what that earlier digest did on five tasks, kept because the batch
happened and its numbers were published.

On the five tasks whose largest tool output is 13,000 characters or more, that digest build came out at a geometric
mean token ratio of **0.867, i.e. 13% fewer tokens** (95% bootstrap interval over tasks 0.783-0.946, or 5% to 22%
fewer). The best single task measured 0.736 (26% fewer); one task's second batch measured 1.011. That figure is
scoped to those five tasks, that digest build and those limits.

## The failure-log demonstration on the current build (19-20 December 2026)

The five-task figures above measure an earlier digest. This is a measurement of the build that is being released,
on one task: a test log that carries a real failure.

Same task, same digest, same prompts, five independent pairs, each in its own working directory with its own ledger.
The plain arm is the host's own agent; the wrapped arm is the same agent with HookBrake's wrapper around it. Each arm
is decided by its own proof: the plain arm counts only if it recorded no compaction, the wrapped arm only if the
wrapper compacted. Totals are the session usage the host recorded, and the ratio is wrapped over plain.

| pair | plain total | wrapped total | ratio | plain retrievals | wrapped retrievals | both correct |
| --- | ---: | ---: | ---: | ---: | ---: | :---: |
| 1 | 20,164 | 15,072 | 0.747 | 0 | 0 | yes |
| 2 | 20,392 | 14,985 | 0.735 | 0 | 0 | yes |
| 3 | 20,459 | 15,083 | 0.737 | 0 | 0 | yes |
| 4 | 41,874 | 15,301 | 0.365 | 0 | 0 | yes |
| 5 | 20,538 | 15,410 | 0.750 | 0 | 0 | yes |

**Median 0.737, so 26.3% smaller. Mean 0.667, so 33.3% smaller.** The mean is the weaker number: it is pulled down by
pair 4, whose plain arm ran 41,874 against roughly 20,400 in the other four. That is a plain-arm outlier, not a
wrapped-arm result - the five wrapped arms sit between 14,985 and 15,410, within 425 of each other. The median is the
better single number for that reason.

Every arm answered correctly, and no wrapped arm fetched the original log back. The rule these five support, together
with the earlier pairs: the saving is real when the compacted form carries the failure the model needs - the failing
test, the expected and actual values, and the lines that make the failure readable.

**Scope.** One task family (a test log with a real failure), one host build (Antigravity 1.6.1), one model
(`gemini-4-hydrogen-high`), five pairs, on the wrapper route. Five pairs is a demonstration with a repeat, not a
benchmark: the task was built to carry a failure rather than sampled from real use, and nothing here is pooled with
any other figure on this page. The local character measures are characters, not tokens; the totals above are the
host's own session usage.

## The comparisons

| Task | Build | Agent | Largest output (chars) | Token ratio | Cost ratio | n pairs | Pass hook vs bare |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| ci8 | digest | codex | 13,483 | 0.806 | 0.638 | 10 | 10/10 vs 10/10 |
| ci8 | stream/gate | codex | 13,474 | 1.001 | 0.940 | 10 | 10/10 vs 10/10 |
| ci8 | stream/gate | codex | 13,370 | 1.096 | 0.979 | 10 | 10/10 vs 10/10 |
| dep7 | digest | codex | 19,148 | 0.822 | 0.768 | 3 | 3/3 vs 2/3 |
| dep7 | digest | codex | 19,148 | 0.893 | 0.702 | 3 | 2/3 vs 2/3 |
| dep7 | digest | codex | 19,148 | 0.989 | 0.957 | 3 | 2/3 vs 2/3 |
| dsc | digest | codex | 1,042 | 0.962 | 0.811 | 10 | 9/10 vs 10/10 |
| flask-wtf | digest | codex | 16,219 | 0.990 | 0.950 | 10 | 9/10 vs 10/10 |
| flask-wtf | digest | codex | 16,219 | 1.011 | 0.928 | 10 | 10/10 vs 10/10 |
| ga | digest | codex | 2,653 | 0.950 | 0.744 | 10 | 10/10 vs 10/10 |
| gtf | digest | codex | 26,101 | 0.736 | 0.586 | 10 | 10/10 vs 10/10 |
| gtf | stream/gate | codex | 26,101 | 0.925 | 0.872 | 10 | 10/10 vs 10/10 |
| jsbf | digest | codex | 48,845 | 0.918 | 0.949 | 10 | 10/10 vs 10/10 |
| rbf | digest | codex | 5,486 | 1.232 | 1.098 | 10 | 10/10 vs 10/10 |
| rbf | passive | codex | 5,486 | 0.961 | 0.844 | 5 | 5/5 vs 5/5 |
| rbf | stream/gate | codex | 5,485 | 0.914 | 0.872 | 5 | 5/5 vs 5/5 |
| rbf | wait hint | codex | 5,486 | 0.875 | 0.948 | 10 | 10/10 vs 10/10 |
| rbf | wait hint | codex | 5,485 | 0.914 | 0.840 | 5 | 5/5 vs 5/5 |
| rbf2 | stream/gate | codex | 22,218 | 0.873 | 0.873 | 10 | 10/10 vs 10/10 |
| rbf2 | stream/gate | codex | 22,176 | 0.978 | 0.907 | 10 | 10/10 vs 10/10 |
| rbf2 | stream/gate | codex | 20,441 | 1.013 | 1.088 | 10 | 10/10 vs 10/10 |
| rbf2 | stream/gate | codex | 16,868 | 1.047 | 0.959 | 10 | 10/10 vs 10/10 |
| tsr | digest | codex | 6,254 | 1.336 | 1.264 | 10 | 10/10 vs 10/10 |
| tsr | stream/gate | codex | 5,354 | 1.068 | 1.040 | 5 | 5/5 vs 5/5 |
| tsr | wait hint | codex | 5,363 | 0.807 | 0.831 | 10 | 10/10 vs 10/10 |
| tsr | wait hint | codex | 5,354 | 0.880 | 0.862 | 5 | 5/5 vs 5/5 |
| flask-login | stream/gate | agy | n/a | 0.947 | 0.972 | 10 | 10/10 vs 10/10 |
| flask-login | stream/gate | agy | n/a | 0.996 | 0.954 | 10 | 10/10 vs 10/10 |

`digest` in the Build column is the development digest builds of 6-8 December 2026, before the size floor
landed on 10 December. Rows in that column under 10,000 characters were measured without a floor, so they
compacted output the shipped build passes through untouched; the floor arrived in 0.5.0, after these runs.

## Summary of the December digest batch

Per-task geometric mean token ratio, Codex, digest build, largest output 13,000 characters or more:


Ratios are tool over bare: below 1.00 means fewer tokens, and the parenthetical is the change in tokens.

- gtf: 0.736 (26% fewer tokens)
- ci8: 0.806 (19% fewer tokens)
- dep7: 0.899 (10% fewer tokens)
- jsbf: 0.918 (8% fewer tokens)
- flask-wtf: 1.000 (0% change)

Across those tasks the geometric mean is 0.867 (95% bootstrap interval 0.783-0.946). The
interval is wide because there are five tasks; that width is part of the result, not a detail to hide.

Priced at the same list rates, the per-task cost ratios on those five tasks, computed the same way:

- gtf: 0.586 (41% cheaper)
- ci8: 0.638 (36% cheaper)
- dep7: 0.802 (20% cheaper)
- flask-wtf: 0.939 (6% cheaper)
- jsbf: 0.949 (5% cheaper)

The geometric mean cost ratio is **0.768, i.e. 23% lower cost** (95% bootstrap interval over tasks
0.646-0.914, or 9% to 35% lower). The best single task is gtf at 0.586 (41% lower), the same run that
bounds the token best. Cost falls further than tokens because compaction removes fresh input, and fresh
input is 61.6% of the cost at these rates while 89% of the tokens are cached re-reads; across the 16
comparisons below 0.97 a 1% token cut became a 1.5% cost cut (median). These remain list-price
equivalents, not bills: the runs used a subscription, where the real resource is quota.

## Antigravity CLI, after the autowrap fix (1 January 2027)

The first Antigravity result that is a win rather than parity, and the narrowest one this page carries.

Conditions: Antigravity CLI `agy` 1.6.7, `gemini-4-hydrogen-high`, build 0.6.0 with the `run_command` autowrap
restored (PR #75, main `399e56c`), on a Google AI Pro trial quota. Fixture F1-biglog: 140 tests, 3 real failures,
`pytest` printing 13,329 characters, which this host caps at 10,239. Eleven interleaved pairs, bare against the
installed path, same prompt, same hidden checks.

| pair | bare tokens | HookBrake tokens | ratio | weighted ratio | calls | compactions | correct |
| ---: | ---: | ---: | ---: | ---: | :--- | ---: | :--- |
| 1 | 28,768 | 29,205 | 1.015 | 0.964 | 14/14 | 1 | both |
| 2 | 32,518 | 28,078 | 0.863 | 0.834 | 15/14 | 2 | both |
| 3 | 31,032 | 28,174 | 0.908 | 0.905 | 14/14 | 2 | both |
| 4 | 51,812 | 27,842 | 0.537 | 0.695 | 14/14 | 2 | both |
| 5 | 28,751 | 26,455 | 0.920 | 0.914 | 14/14 | 2 | both |
| 6 | 32,613 | 27,522 | 0.844 | 0.946 | 14/14 | 2 | both |
| 7 | 29,965 | 28,087 | 0.937 | 0.999 | 14/14 | 2 | both |
| 8 | 28,817 | 28,102 | 0.975 | 1.015 | 14/14 | 1 | both |
| 9 | 30,569 | 27,247 | 0.891 | 0.911 | 14/14 | 2 | both |
| 10 | 31,396 | 27,522 | 0.877 | 0.851 | 14/14 | 2 | both |
| 11 | 35,037 | 27,757 | 0.792 | 0.869 | 14/14 | 1 | both |

**Median 0.891 raw tokens** (mean 0.869, range 0.537-1.015, 95% interval 0.795-0.944, ten of eleven pairs favour
HookBrake) and **0.911 at list weights** (mean 0.893, interval 0.837-0.949, ten of eleven). Pair 4 is a prompt-cache
miss in the bare arm (51,812 tokens with 46,003 cached against about 60,000 in its neighbours), so it is also measured
without: raw median 0.900, interval 0.862-0.942; weighted median 0.912, interval 0.869-0.958. The intervals exclude
1.0 with the pair in and with it out.

Mechanism, and why it is a small number: compaction fires exactly once per run, when the 13,329-character output meets
the 10,239-character cap, and the largest output the model receives falls to 2,960-3,355 characters. The call count is
14 in every arm, so nothing was saved by doing less; the saving is entirely in what each call carries. All 22 runs
pass the hidden checks, every run changes the same three files (+3 to +6/-3 lines), and `tests/` is untouched.

**What this does not cover.** It is not a general saving. On the same host and build, the family where output volume
dominates (F8-bigout, a 153,740-character log) measured a wash over sixteen pairs: raw median 0.983, interval
0.919-1.110, because the host truncates at 10,239 characters and the bare arm often greps instead of reading. On the
multi-file feature family (F3) compaction never fired at all in nine guarded runs, because its largest output is about
2,200 characters, under the 10,000-character floor, so there is no compaction result for that family either way. It
clears the project's 0.90 bar on raw tokens (0.891) and misses it on the weighted measure (0.911) by a point. Nothing
here speaks to a host that delivers tool output whole, to a log of another size, or to a model other than
`gemini-4-hydrogen-high`.

### The lean digest, and why it is not shipped (1 January 2027)

A lean digest was built and measured because the obvious next question is whether a smaller digest saves more. It
carries no head or tail context: the failure lines, the identity of every failure, the counts and the retrieve
pointer, and nothing else. It fires only when it is smaller than the output the agent would have produced for itself
on that command, and declines rather than firing when it would be larger.

On the same family and host as the result above it measured **0.934 raw (95% interval 0.865-1.142, five of eight
pairs favouring it) and 0.979 weighted over eight interleaved pairs**, against the ordinary digest's 0.891 and 0.911.
It is worse, and the call counts say why: the bare and ordinary arms both use 14 calls, while the lean arm uses 15 or
16 in five of eight pairs. The head and tail context that the lean digest removes is what keeps the model from going
back for a second look, so about 1,800 characters of context are cheaper than the call they prevent.

It was closed unshipped, with the branch kept as the record (PR #78). The ordinary digest is the one to use; the lean
variant is recorded here so the same proposal can be answered with a measurement next time it comes up.

The same batch also ran the cost-pressure instruction on this host (27 sessions over F8, F3 and F1). It added a
consistent 3.5% on F1 (C over B 0.965, 0.968, 0.961) and nothing on F3 (median 1.005), so it is recorded here as a
separate lever with one narrow positive and no general claim.

## What these numbers do not establish

- **No per-task guarantee.** Typical error on a prediction is 0.06-0.10 on the ratio, worst observed 0.36. Any
  single task can come out worse than the model says.
- **Nothing for Claude, Cursor, IDEs or API-billed usage.** None were tested.
- **No cost claim for Antigravity.** There is no published price table in the records, the rates used here are
  assumed, and the measured effect there is parity with a wide spread (the two Antigravity rows above).
- **No competitor comparison.** One exists, on Antigravity only, from a single 15-run batch: not enough to
  publish.
- **No saving on small-output tasks.** Under 10,000 characters of output the digest has nothing to earn: the
  shipped size floor passes anything smaller through untouched on every path that compacts.
- **The old 8-14x figures do not transfer.** They came from a no-cache runner that re-sent one 88k-token output
  in six turns; real agents cache most of that.

## How to read a row

`n pairs` is how many paired runs that batch contains. `Pass hook vs bare` is the task's own checks passing in
each arm: if the tool arm passes less often, the ratio is not a saving at any price. A batch where the two arms
passed equally and the ratio is near 1.00 is the honest picture of a task with nothing to compact.
