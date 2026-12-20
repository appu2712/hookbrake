# Net costing of the routed index: what the model reads, plus what it must fetch

The gross figure from cohort 9 (2,869 against 6,826, a 58% cut) is not a net figure. A net figure charges the payload
**and** the retrieval the payload makes necessary. This document costs both, per file, under three cases.

Measured 18 December 2026 on the cohort-9 files at `b56ece4`, with the routed index the controller builds. Local
characters only.

## The three cases

- **A - the model answers from the index alone.** It reads the payload and never fetches.
- **B - the model retrieves once.** It reads the payload and one retrieval of the detail it needs.
- **C - the model retrieves the whole original.** Worst case, and the case a recovery route with no bounded reader
  actually forces.

Two routes are costed, because they differ:

- **As shipped**: the payload names `hookbrake artifact <handle>`, whose only reader returns the whole original. One
  retrieval is therefore the whole original, so B and C cost the same.
- **With the artifact event-indexed**: `hookbrake retrieve <handle> --event <id>` returns one event block with three
  context lines. B becomes a bounded read.

## Per file

| File | Native | Index | One retrieval, shipped | Net A | Net B (shipped) | Net C | One event, if indexed | Net B (indexed) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pytest_tracebacks.txt` | 2,142 | 314 | 2,142 | **+1,828** | **-314** | -314 | 307 | +1,521 |
| `jest_failures.txt` | 1,133 | 368 | 1,133 | **+765** | **-368** | -368 | 255 | +510 |
| `cargo_test_failures.txt` | 1,652 | 288 | 1,652 | **+1,364** | **-288** | -288 | 232 | +1,132 |

## Which case each fixture needs

All three, as they exist, need **case B**. Each fixture is a failing test run; the question it exists to answer is
which test failed and what it said. The index gives the test's name and its place. It does not give the failure message
or the assertion values, which are the answer. So the model must retrieve.

**As shipped, that makes the index a net loss on every one of the three files**: -314, -368, -288 characters. The gross
58% is a cut in the first read and a charge on the second, and the charge is larger than the cut.

If the artifact were event-indexed, case B would be a bounded read and the net would be positive: +1,521, +510, +1,132.
That is not what shipped. It is one small change (index the artifact when the index candidate is built) and it needs its
own cohort before any number is quoted.

## When the index is genuinely a saving: case A files

The index saves only when the model never needs the detail, and the net is then exactly the gross. That is a real
category, and it is specific: a file whose question is **"did anything fail, and where"** - a triage read where the
model is deciding whether to look further, a re-check of output it has already read, a pass/fail gate over a CI log. It
is not a file whose question is **"what went wrong"**, which is every fixture in these cohorts.

So the honest sentence is: **the index pays when the model is triaging and costs when it is diagnosing.** Nothing in the
controller can tell those apart from the payload alone, and this document does not propose that it try.

## The dense log

The controller chose the compactor's stated-omission payload: 4,395 characters from a 7,352-character log of 120
diagnostic lines.

| Case | What is charged | Net |
| --- | --- | ---: |
| A - payload alone | 4,395 | +2,957 |
| B - payload + a 40-line window around a site | 4,395 + 2,439 | **+518** |
| C - payload + whole original | 4,395 + 7,352 | -4,395 |

So a 60% payload that still needs one look at the source keeps only 7% of its gross saving, and if the reader takes the
whole original it is worse than native. This is recorded, not acted on: the controller holds no preference about dense
logs, and the choice is the user's.

## What is not measured

- Characters, not tokens, and no tokenizer run.
- One retrieval, not the model's real behaviour. Whether a model reading an index actually retrieves, and how often, is
  a different experiment and has not been run.
- The event-indexed route is costed from `artifacts.retrieve(mode="event", context=3)` on these files; it is not wired
  into the controller.
