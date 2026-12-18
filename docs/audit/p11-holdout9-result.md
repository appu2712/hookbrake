# Cohort 9 result: the indexed candidate is chosen on three of four files, and what that saving is

Preregistered at `b525872`, before any file was scored. Run once, 18 December 2026. Local characters; zero sessions,
zero provider tokens, zero spend.

## Result

| File | Native | Chosen | Payload | What the payload is |
| --- | ---: | --- | ---: | --- |
| `pytest_tracebacks.txt` | 2,142 | `diagnostics-indexed` | 314 | index of 2 events + handle |
| `jest_failures.txt` | 1,133 | `diagnostics-indexed` | 368 | index of 2 events + handle |
| `cargo_test_failures.txt` | 1,652 | `diagnostics-indexed` | 288 | index of 2 events + handle |
| `dotnet_build_errors.txt` | 1,899 | decline, native stands | 1,899 | no candidate applies: the parser returns no events |

Total 2,869 against native 6,826. The best single simple arm is native at 6,826, because every other arm is either
refused or larger, so the controller is noninferior on the total and on every file, with zero unsafe emissions.

That is the gross figure, and it is not the number that matters. See the net costing below: on these files the index is
a net loss once the retrieval it requires is charged.

## The gross figure is not the net figure

Net costing (`docs/audit/index-net-costing.md`) charges the payload **and** the retrieval it makes necessary. These
fixtures all need one retrieval, because their question is what the failure said, and the shipped route returns the
whole original in one read. So the net on the three chosen files is **-314, -368 and -288 characters**: the index is a
net loss on every file where the model needs the detail. It pays only when the model never fetches (a triage read), and
then the net equals the gross. With the artifact event-indexed, one retrieval would cost 307, 255 and 232 characters
and the net would be +1,521, +510 and +1,132 - but that is not what shipped.

## What this saving is, and is not

It is a cut in what the model reads, not in what it can still reach. The model sees two lines per file and a handle;
every fact is in the stored original, which the verifier read back and compared before the candidate was admitted. The
58% total is not comparable with any earlier cohort's number: cohorts 6 to 8 measured renders that show the facts, and
this measures a pointer that does not. It is reported on its own and should stay that way.

The index states what it shows ("index of 2 events") and names its route, rather than claiming a fact count it did not
check. `facts_verified` is `None` for it by construction: nothing was compared fact by fact, and the candidate is never
reported as if something had been.

## Correction to my previous report

I said the indexed candidate "clears the gate at 88 to 92 percent and was never offered". The second half was wrong in
an important way: it was offered and excluded, deliberately, by the p11 preregistration on a recorded measurement -
2,746 characters against 1,399 for the event renderer on a 6,697-character log (`docs/audit/p11-preregistration.md`,
`candidate.py` and `p11_eval.COMPARATORS` all record it). I found that decision only after wiring the strategy in, and
I should have looked before claiming an oversight.

What actually changed is the circumstance that measurement described: on these four families the event renderer is now
refused by the loss definition, so the index is not competing with an available render. The index ranks last, so on any
file where the event renderer verifies and is smaller, the renderer still wins.

I also said the raw index "clears the gate". It does not: it names no handle, and the definition now requires a named
route before it treats an index as disclosed. The 174/228/148 figures I quoted were the unrouted index, measured by a
definition that accepted "retrieve by identity" as a route. The routed index is 314/368/288, and that is the candidate
scored here.

## Dense logs: what the controller does when every line matters

On a log of 120 lines where every line is a diagnostic, the controller does not decline and does not index. The index
is roughly as large as the original, so it loses on size; the compactor offers a stated-omission payload at about 60%
of the original, and the controller chooses it. The cut is disclosed and recoverable, not silent - but the controller
has no notion of "this log is dense, so leave it alone". It cannot tell a noisy log from a dense one; it applies the
same route to both and relies on the disclosure to keep it honest. Whether that is acceptable is a policy question, not
a defect in the gate, and it should be answered before any number from this mechanism goes in front of the user.

## Limits

- Characters, not tokens; four generated files, one per family; the same families as cohorts 6 to 8.
- Nothing here measures whether a model reading an index answers as well as one reading the render. That is a
  different experiment and it has not been run.
