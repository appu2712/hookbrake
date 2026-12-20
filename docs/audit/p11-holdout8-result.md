# Cohort 8 result: the gate refuses every candidate the controller builds, and one it never builds would pass

Preregistered at `05fa019`, before any file was scored. Run once, 18 December 2026. Local characters; zero sessions,
zero tokens, zero spend.

**Verdict: rules 2 to 6 pass and mean little, because every file declines. Total 6,825 characters, exactly native, zero
saving, zero unsafe emissions. Rule 1 fails on three of four files: the payloads the controller can build drop facts.**

## Per file

| File | Controller | Why | Payload the gate refused |
| --- | --- | --- | --- |
| `pytest_tracebacks.txt` | decline, native stands | `diagnostics-events` rejected as unsafe | 762 chars: **1 of 5 places absent** - the traceback frame `/work/svc/app/calc.py:12`, the actual raise site |
| `jest_failures.txt` | decline | `diagnostics-events` rejected as unsafe | 354 chars: **2 of 5 assertion values** neither shown nor counted |
| `cargo_test_failures.txt` | decline | `diagnostics-events` rejected as unsafe | 254 chars: 2 values rendered as placeholders **and** both places absent |
| `dotnet_build_errors.txt` | decline | no candidate built at all (`not_applicable`) | the parser returns nothing for this form, so nothing is offered |

So the split asked for is: three of the four declines are "the payload drops a fact"; the fourth is "the controller
built nothing to check". None of the four is "the saving was too small", even though that is the reason string all four
record (see the second finding).

## Finding 1: the gate refuses everything the controller builds, and the candidate that passes is never built

On the three files where the controller builds a payload, `diagnostics-indexed` clears the loss definition outright -
174, 228 and 148 characters, an 88-92% cut with every fact accounted for. The controller never considers it: its
strategy list is `native`, `compactor`, `diagnostics-events`. The honest end state is therefore not "nothing can be
saved on these families" but "the controller does not build the candidate that clears the gate". That is a defect in
the controller's strategy list, not in the loss definition, and it is the next thing to fix.

## Finding 2: the decline reason mislabels an unsafe refusal

Every file records `no_candidate_clears_the_gain_floor`, while the per-candidate record says
`unsafe:text coverage: ...`. A refusal and a saving too small are different findings and the top-level reason should say
which. As it stands a reader of the decision record would conclude the payloads were safe but not worth it, which is the
opposite of what happened.

## The dispute with the scoring script, settled

The old `tools/score_holdout6.py` kept its own loss list and reported 3 of 7 lines dropped on a payload the definition
passed. On those three lines: **the checker was right on one and too strict on two.**

- Right: `File "/work/svc/app/calc.py", line 12, in divide`. The payload really does drop the raise site. The definition
  was too loose here only because its location check was in bulk, which is now fixed; both agree it is a loss.
- Too strict: the two `FAILED <path>::<test> - <reason>` lines. The payload carries the identity in its canonical FAILED
  section and the reason in its E lines; the checker demanded the whole line verbatim. Nothing was lost.

The checker now asks `coverage.extraction_coverage` and keeps no list of its own.

## What this cohort does not establish

- Nothing about savings on real work: characters, not tokens; four generated files.
- Nothing about whether wiring `diagnostics-indexed` into the strategy list would clear the gain floor, the artifact
  route, or the stated-omission standard. That is a change with its own cohort.
- Nothing about families outside these four.
