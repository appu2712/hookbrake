# Cohort 10 result: the event-indexed route, gross and net

Preregistered at `b23c144`, before any file was scored. Run once, 18 December 2026. Local characters; zero sessions,
zero provider tokens, zero spend.

## Gross

| File | Native | Chosen | Payload |
| --- | ---: | --- | ---: |
| `pytest_tracebacks.txt` | 2,143 | `diagnostics-indexed` | 317 |
| `jest_failures.txt` | 1,133 | `diagnostics-indexed` | 394 |
| `cargo_test_failures.txt` | 1,653 | `diagnostics-indexed` | 298 |
| `dotnet_build_errors.txt` | 1,898 | decline, native stands | 1,898 |

Controller total 2,907 against native 6,827; best simple arm is native; zero unsafe emissions; one decline (the dotnet
form, where the parser returns no events).

## Net, by `tools/net_cost.py --cohort 10`

A = payload alone; B = payload plus one retrieval of the event the payload names; C = payload plus the whole original.

| File | Native | Payload | One event | Whole | Net A | Net B | Net C | Route |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `pytest_tracebacks.txt` | 2,143 | 317 | 308 | 2,143 | +1,826 | **+1,518** | -317 | bounded |
| `jest_failures.txt` | 1,133 | 394 | 255 | 1,133 | +739 | **+484** | -394 | bounded |
| `cargo_test_failures.txt` | 1,653 | 298 | 232 | 1,653 | +1,355 | **+1,123** | -298 | bounded |
| chosen only | 4,929 | 1,009 | 795 | 4,929 | +3,920 | **+3,125** | -1,009 | |

## What the numbers say

The net is positive in the case these files need - one event retrieval - and negative if the model reads the whole
original. So the gain does not depend on the file; it depends on the model asking a question one event can answer. A
file that needs several events read is a different case. Measured on the same two files: two event reads leave the jest
file at +156 and the cargo file at +920; four leave jest at -427 and cargo at +485. So the same file is a saving or a
loss depending only on how much of it the question needs.

That is the honest shape of this mechanism: **it saves when the model's question is narrow enough to be answered by the
events the index names, and costs when it is not.** The index does not know which question it will be asked, and nothing
here makes it try to guess.

## Limits

- Characters, not tokens; one event block with three context lines is the retrieval cost, not a model's real retrieval.
- The same four families as cohorts 6 to 9.
- Whether a model reading an index answers as well as one reading the render is still untested; the experiment is
  specified in [unresolved-risk-register.md](unresolved-risk-register.md) and not run.
