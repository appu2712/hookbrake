# The first metric: model calls per correctly completed task, measured on the runs already recorded

The supervisor's ordering puts model calls first, provider tokens second, cost per solve third, and says the 22.1%
call-reduction opportunity stays modelled until it is measured. This is the instrument, and the first measurement it
produces on data already in the repository - no allowance spent.

## The instrument

`canary_guards.model_calls(events)` returns `{"calls", "tool_calls", "basis"}`.

The hosts do not report a request count. Codex's event stream reports tokens and items; it never says "this run made N
requests". So the count is **derived**: one initial request, plus one further request for every tool call, because the
result of a tool call has to go back to the model to be read. That makes it:

- a **lower bound** on requests, since a request that produced neither a tool call nor a final answer is invisible, and
- an **exact count of the model's turns through the tool loop**, which is the quantity a wrapper can change: it changes
  how much the model has to read, and it can change whether the model needs another command at all.

Every figure from it is labelled derived. It is never mixed with a host-reported number without saying which is which.

## What it says about W3, from the recorded event streams

All twenty runs of the stratified set, recounted from `runs/p13-w3/events/`:

| task | arm | model calls per run | mean |
| --- | --- | --- | --- |
| `explore-build-log` | native | 2, 2, 2, 2, 2 | 2.0 |
| `explore-build-log` | wrapped | 2, 2, 2, 2, 2 | 2.0 |
| `debug-large-test-log` | native | 2, 2, 2, 2, 2 | 2.0 |
| `debug-large-test-log` | wrapped | 2, 2, 2, 2, 2 | 2.0 |

**The wrapper does not reduce model calls on these tasks, and on this evidence it cannot.** The task shape is one
command and one answer: run `bash task.sh`, read the output, answer. Two round trips either way. The 11.8% saving W3
measured is a saving in **tokens per call**, not in calls.

That is worth stating plainly because it corrects an expectation rather than confirming one:

- The modelled 22.1% call-reduction opportunity is **not** what the wrapper route delivers on these tasks. It remains
  modelled, and nothing in W2 or W3 measures it.
- A wrapper reduces calls only where a large output would have forced the model to take another step - a second command,
  a `grep`, a paging read, a re-run with a narrower scope. None of the five benchmark tasks has that shape. They were
  designed to test whether compaction is safe and whether it saves tokens, and they do that; they cannot test call
  reduction, because they have no follow-up step to eliminate.
- So call reduction needs its own tasks, built to have a follow-up that a compacted output makes unnecessary, and its
  own canary pair. That is P08 work, not a re-reading of W3.

## The gate

`canary_gate(positive, negative, arm=...)` returns a `Guard` and is the only thing that can authorise an arm to spend:

- the **positive** canary must show the mechanism reached the model (the wrapped arm's model-visible output carries the
  wrapper's marker and differs from native's);
- the **negative** canary must show the arm stays inert where it should (a control command comes back byte-identical).

Either failing returns `BLOCKED` with the reason, and no further run in that arm is authorised until it passes. W1's
design error - a guard and a task that could not both be satisfied - is why this is a gate now rather than a checklist
item: a canary that cannot pass is a canary to fix, not a null result to report.

Tests: `tests/test_model_calls_and_canary_gate.py`, 8 cases, including that a stream which emits both `item.started` and
`item.completed` for the same call counts it once.
