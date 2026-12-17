# What a session costs, and what the host will not tell us

Precondition 8 of the supervisor's list asks that token consumption, estimated list-price cost, actual billing, tool
calls, model requests and subscription quota be separated. This records what the host reports, what it does not, and what
the fourteen archived comparison sessions actually show. Nothing here needs a live call: it is read from streams already
on disk.

## What the host reports

From the archived streams, not from documentation:

- **A usage block on every `agent_response` step.** Per-turn token counts exist, including cache reads and thinking tokens.
- **A usage block on the terminal `result` event.** In all fourteen sessions its `total_tokens` equals the sum of the
  per-turn blocks exactly.
- **For every tool step: the tool name, its parameters and its full output.** So tool calls and their sizes are countable.
- **`num_turns` on the result event, which is not the turn count.** It reads 1 for sessions with eight response steps, so
  anyone using it as a model-request proxy would undercount by a factor of eight.

## What it does not report

- **Provider requests.** Unknown, and left unknown.
- **Model requests.** No count exists; the number of response steps is a count of turns, which is the closest observable.
- **Actual billing.** None: this is a subscription, not metered billing.
- **Which model served a session.** Not in the stream, not in the conversation record. Hence the model is pinned by
  argument and recorded as such.
- **Quota.** Only through `agy usage`, a separate instrument that reports percentages, not tokens.

`hookbrake.accounting.from_stream` produces that record and leaves the three unknowns as `None`, never zero, so a missing
number cannot be read as a free one. Six tests in `tests/test_accounting.py`.

## The fourteen sessions

| task | pair | arm | tokens | turns | tool calls | tool output chars |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| masked-second-defect | p1 | native | 36,533 | 9 | 12 | 6,505 |
| masked-second-defect | p1 | hookbrake | 30,110 | 8 | 9 | 4,754 |
| measure-then-change | p1 | native | 29,358 | 7 | 11 | 680 |
| measure-then-change | p1 | hookbrake | 28,822 | 7 | 9 | 887 |
| misleading-upstream-log | p1 | native | 38,995 | 8 | 9 | 2,471 |
| misleading-upstream-log | p1 | hookbrake | 33,702 | 8 | 14 | 1,457 |
| masked-second-defect | p2 | native | 33,372 | 9 | 10 | 7,079 |
| masked-second-defect | p2 | native | 32,573 | 8 | 11 | 4,967 |
| masked-second-defect | p2 | hookbrake | 41,973 | 11 | 13 | 7,580 |
| masked-second-defect | p3 | native | 27,132 | 7 | 9 | 3,858 |
| masked-second-defect | p3 | hookbrake | 38,961 | 10 | 12 | 6,538 |
| measure-then-change | p2 | native | 26,489 | 7 | 6 | 784 |
| measure-then-change | p2 | hookbrake | 30,265 | 8 | 10 | 957 |
| measure-then-change | p3 | native | 29,727 | 8 | 9 | 536 |

## What the table says

1. **Tokens are mostly turns.** Tokens per turn sit in a narrow band, median 3,886 and range 3,708 to 4,874, and the
   correlation between a session's token total and its turn count is 0.862. The arm that took more turns spent more
   tokens in every pair; the arm that took fewer spent fewer.
2. **Tool output is too small for compaction to matter.** Median total tool output is 3,165 characters and the largest
   session in the set is 7,580 characters. A mechanism whose job is to compact tool output has almost nothing to work on
   in this family, which is consistent with the observed differences being turn-count differences rather than payload
   differences.
3. **Cache reads dominate the input side** at 71.7% of input plus cache-read tokens. That is the same shape as the Rust
   wait-hint result: the cost of an extra interaction is a cached-context re-bill, so removing an interaction is worth
   several thousand tokens and compacting a small output is worth almost nothing.

The lever this points at is the one the supervisor named: fewer unnecessary interactions. It is not compaction, and the
accounting separates them cleanly enough to say so.
