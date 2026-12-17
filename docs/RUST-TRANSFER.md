# Does the Rust wait-hint saving transfer? What we can settle offline, and what we cannot

The supervisor asked for the mechanism behind the measured Rust saving and whether the same reduction in unnecessary
agent interactions can be achieved safely across other task families. This is the offline half. Nothing here spends model
allowance, and nothing here claims a saving.

## The measurement being explained

Codex, a hook telling the model to wait up to 30 seconds on build and test commands, Rust, ten runs in one batch: 0.875x
tokens, interval 0.75 to 0.998, about 15.4k tokens fewer per round, empty polls falling from 0.9 per run to 0. Priced, it
was only about 5% cheaper, because the polls it removed were cached tokens. A do-nothing hook in the same batch cost
nothing at 0.96, which is what rules out hook overhead as the explanation.

## The mechanism

Codex returns command output inline only when the command finishes inside its 10-second default; otherwise the model polls.
On a machine roughly 30% slower at midday, a Rust build that took 8.5 seconds took 10.2, crossed the threshold, and the
model spent extra polls, each re-billing about 17k tokens of cached context. Telling the model to wait removed the polls.
The saving is not compaction and not prose: it is the prevention of an interaction whose cost is a full cached-context
re-bill.

That gives the transfer question a precise shape, narrower than "does the hint help":

1. Does the host have an inline-output threshold at all?
2. Do the task family's commands regularly cross it?
3. Does a wait instruction prevent the poll without stalling commands that were fast anyway?

The third is where Codex's own 1-second wait on jest is the counter-example: there the host already solved it, and a hint
would be pure overhead.

## What our own data says about the second question

Across the fourteen archived comparison sessions there are 144 tool calls with a reported duration:

| statistic | value |
| --- | --- |
| median | 0.52 s |
| 90th percentile | 0.93 s |
| slowest | 2.85 s |
| calls at or over 10 s | **0** |
| calls at or over 5 s | 0 |
| calls over 1 s | 11 of 144 |

So in this task family, on this host, **the trigger condition never occurs**. No command came close to a ten-second inline
threshold, which means there were no polls to remove and no interaction for a wait instruction to prevent. The Rust saving
cannot transfer here for a reason that has nothing to do with the hint's quality: the tasks do not have long commands.

That is worth stating plainly rather than as a negative result about waiting. The mechanism is real, it is the same lever
our accounting identified - an extra interaction costs a cached-context re-bill - and it simply has no purchase on fixtures
whose slowest command takes 2.85 seconds.

## What a transfer test would need

A task family whose commands regularly cross the host's inline threshold: builds, test suites, compiles, migrations,
anything measured in tens of seconds. Rust was such a family. The four adaptive fixtures are not, and neither is anything
else in the current set.

The measurement to make first, before any hint is written, is the distribution of command durations for the candidate
family against the host's own threshold. If the family's median command finishes well inside the threshold and only a
handful cross it, the hint has almost nothing to act on; if a large share cross it, the hint is worth writing and the
experiment is worth running. That distribution is measurable offline for any family we can run locally, and it is the
cheapest question in this whole strand.

## What this does not settle

- Whether a wait instruction is safe on a host we have not tested. The failure mode is a hint that stalls fast commands,
  which is why the Codex jest case matters: the instruction has to be conditional on the command, or the host has to be one
  where waiting costs nothing.
- Anything about a family whose commands are long. That is the case the mechanism was built for and the one we cannot test
  without such a family.
- Provider request counts, which the host does not report, so "one poll" is observable only as one turn, not as one
  request.

## The fixture family that makes the duration question answerable

`hookbrake.bench_durations` builds a command family whose durations deliberately straddle a threshold, and measures every
case on the machine rather than trusting a nominal figure. Eight cases: three comfortably under, three around the
threshold, two comfortably over.

Measured on this machine at a ten-second threshold with a one-second margin:

| case | target | measured | band |
| --- | ---: | ---: | --- |
| under-a | 1.0 s | 1.017 s | under |
| under-b | 2.5 s | 2.519 s | under |
| under-c | 4.5 s | 4.519 s | under |
| near-low | 9.0 s | 9.020 s | near |
| near-exact | 10.0 s | 10.023 s | near |
| near-high | 11.0 s | 11.019 s | **over** |
| over-a | 12.5 s | 12.520 s | over |
| over-b | 14.0 s | 14.019 s | over |

Half the family crosses the threshold and two cases sit inside the margin, which is the marginal band where a host's
threshold decides whether a poll happens. Note `near-high`: designed as marginal, measured 11.019 against a 10-second
threshold with a 1-second margin, and therefore classified `over`. The family reports that as drift rather than quietly
re-labelling it, because a fixture that assumed its own durations would reproduce exactly the trap the Rust build fell into
when the machine got slower at midday.

**This is a fixture, not a finding.** It produces the conditions under which the wait-hint mechanism could be tested on a
family with long commands. It measures no model and no saving.

## A real workload: this repository's own suite

The adaptive fixtures cannot pull the lever because nothing in them takes longer than three seconds. This repository's
suite is the opposite case, and it is a real workload rather than a synthetic sleep.

`hookbrake.bench_longcmd` builds two tasks from it. Each seeds a break in one source file - one inverts the exit-code
comparison in the failure classifier, the other inverts the drift comparison in the freeze check - and grades on the full
suite. The prompt does not say where the break is and the tests are frozen, so the signal arrives with the suite rather
than with a lucky targeted run.

Measured on this machine, four runs, nothing else running:

| task | broken | solved |
| --- | ---: | ---: |
| suite-break-interactions | 140.99 s, exit 1 (6 failed) | 137.22 s, exit 0 |
| suite-break-freeze | 140.79 s, exit 1 (3 failed) | 137.00 s, exit 0 |

**Every command crosses a ten-second inline threshold, by a factor of fourteen.** Where the adaptive family's slowest
command was 2.85 s, these sit at 137 to 141 s, and the broken runs fail exactly as designed with the failure visible only
in the suite output.

What that establishes, and what it does not:

- **Established:** this workload has the shape the Rust lever needs. A host with a ten-second inline-output threshold
  cannot return these inline, so a session here either blocks or polls, and the difference between those two is the
  mechanism the supervisor asked about.
- **Not established:** that a wait instruction helps, that the host polls rather than blocks, or that the saving transfers.
  Those need a live session, and the comparison is stopped.
- **A limitation worth naming:** these commands sit so far above the threshold that they say nothing about the boundary
  case. The Rust build crossed it by two tenths of a second, which is where machine speed decides the outcome. A family
  that is decisively over the threshold tests the mechanism but not the marginal behaviour, and the marginal behaviour is
  where a hint is most likely to be either useless or harmful.

Four runs, as asked. This is a fixture and a distribution, not a finding.
