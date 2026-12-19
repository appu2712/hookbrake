# Model-call accounting, rebuilt: separate fields, unknowns left unknown

The supervisor's item 1 is a correction to what this programme reported at 15:38. The first instrument derived round
trips as "one initial request plus one per completed tool call". That is a serial-loop derivation. As soon as a host
returns several tool calls from one turn, or runs them in parallel, the loop collapses and the formula overstates. It has
been replaced.

## What the instrument reports now

`canary_guards.call_accounting(events)` returns, each counted separately:

| field | what it is | how it is obtained |
| --- | --- | --- |
| `provider_requests` | requests actually sent to the provider | **unknown** - the host reports tokens and items, never a request count. Left `None`. |
| `model_turns` | assistant outputs observed | counted from `agent_message` items |
| `tool_calls` | tool-call items | counted once each, even when the host emits both `item.started` and `item.completed` |
| `tool_batches` | maximal runs of tool calls with no assistant message between them | counted from the event order |
| `polling_operations` | tool calls that wait rather than work (`sleep`, `wait`, `tail -f`, health checks, `pgrep`) | counted from the command text |
| `inferred_round_trips_lower_bound` | `model_turns + tool_batches` | derived, and labelled a lower bound |
| `inferred_round_trips_upper_bound` | `model_turns + tool_calls` | the old serial figure, now labelled an upper bound |

The point of the two bounds is that the truth sits between them and the stream cannot say where. A batch of five calls
returned together costs one result-carrying request, not five, so the serial figure is the ceiling, not the count.

## Re-reading the recorded data under the new fields

All twenty W3 runs, recounted from `runs/p13-w3/events/`:

| task | arm | model turns | tool calls | batches | polls | lower bound | upper bound | provider requests |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `explore-build-log` | native | 2,2,2,2,2 | 1,1,1,1,1 | 1 each | 0 | 3 | 3 | unknown |
| `explore-build-log` | wrapped | 2,2,2,2,2 | 1,1,1,1,1 | 1 each | 0 | 3 | 3 | unknown |
| `debug-large-test-log` | native | 2,2,2,2,2 | 1,1,1,1,1 | 1 each | 0 | 3 | 3 | unknown |
| `debug-large-test-log` | wrapped | 2,2,2,2,2 | 1,1,1,1,1 | 1 each | 0 | 3 | 3 | unknown |

**What changes:** the figure moves from 2 to 3, because the new count distinguishes the two assistant turns the stream
actually shows from the single tool call between them. The old number was one turn plus one call; the new lower bound is
two turns plus one batch.

**What survives:** the flat reading. Every arm on both tasks has identical counts, so the conclusion stands - the wrapper
does not reduce round trips on these tasks, and these tasks cannot show a reduction because there is no follow-up step
to remove. What does not survive is calling the old figure a count of anything: it was an inferred number from a formula
that is wrong for parallel and batched tool use, and it is now an upper bound with a lower bound beside it.

Every figure above is counted from the event stream or labelled derived. `provider_requests` is unknown for all twenty
runs and stays unknown.

## Why this matters for the metric that counts

The supervisor's first metric is model requests per correctly completed task. This instrument cannot report it - the
host does not say. What it can report is the interval the true request count must lie in, plus the exact tool-call and
batch counts. Any claim about request reduction therefore needs a host that reports requests, or a proxy the supervisor
accepts, and until one exists the metric stays partly unmeasured rather than filled in with a derivation.

## Tests

`tests/test_call_accounting.py`, 10 cases: unknown requests stay `None`; a single call sequence counts one turn, one
call, one batch; two calls returned in one batch give lower bound 2 and upper bound 3; sequential calls are two batches;
a call emitted as both started and completed counts once; polling is counted separately; a stream with no tool calls
reports one turn and no batch estimate.
