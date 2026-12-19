# Round-trip task family (correction 6)

Written before any harness, because the last three attempts failed by measuring the wrong thing competently. The property
every task below must have: **the fact the model needs is not available to the person who wrote the fixture**, so it
cannot be handed to a script in advance. That is exactly what the retracted comparator lacked.

## What disqualified the previous fixtures

In `wide-trace-cause` and `lockfile-contradiction`, the answer was known when the fixture was written, so the "native"
arm could be a script with the route and the package already in its command line. Beating that measured scripting, not
agency. Any replacement must make the decisive step depend on something produced at run time, inside the session, by the
agent's own actions.

## The four tasks

Each names: what the model must discover, why a script cannot be handed it, and what a round-trip saving would look like
if it exists.

### T1 — a defect whose cause is only visible after the first fix

A repository with a test suite that fails for one reason and, once that is fixed, fails for a second, different reason
that was masked by the first. The second cause is not reachable from the initial error text: the first failure aborts the
run before the second is reached.

- **Must discover:** that there is a second defect at all, and what it is.
- **Not handable:** the second failure does not exist in any artefact until the first is fixed, so no script can be
  written with it in hand. The model must fix, re-run, read, and decide.
- **Possible saving:** the re-run's output is large and the model needs one line of it. Compaction and local retrieval
  act here; a local join does not, unless the agent asks a question about the new failure.

### T2 — a change whose correct shape depends on a runtime measurement

A performance or correctness requirement stated as a property ("this endpoint must not exceed N ms under the fixture
load"), with no existing implementation. The agent must measure, choose an approach, implement, and re-measure.

- **Must discover:** the actual baseline number, and whether its change moved it.
- **Not handable:** the number does not exist until the agent runs the harness, and the second number depends on what it
  wrote. A script cannot carry either.
- **Possible saving:** repeated large measurement outputs, where each round reads a lot to extract one figure.

### T3 — a failing integration across two services, with one misleading log

Two local services, a request path that fails, and a log that points at the wrong component (a plausible, wrong error).
The true cause is a state change in the second service.

- **Must discover:** that the obvious log line is a decoy, and which state transition actually broke it.
- **Not handable:** the decoy is designed to be the answer a script would print. Distinguishing them requires running
  both services, reproducing, and reasoning about what changed between two runs.
- **Possible saving:** the reproduction output is large; the agent needs the transition, not the noise.

### T4 — recovery from a tool failure mid-task

A task that must continue after a command fails in a way that requires a different approach (a missing dependency, a
permission, a partial write). The correct recovery depends on the exact failure.

- **Must discover:** what failed, and which of several recoveries is valid here.
- **Not handable:** the failure is generated at run time and the recovery depends on its exact text; a script would have
  to enumerate every failure mode, which is the task itself.
- **Possible saving:** the failure output is long and only a few lines matter; and after recovery, the agent re-reads
  state it already saw.

## What counts as evidence

- The native arm is **a real agent in a real host** with its full toolset. No scripted stand-in, no pre-written command
  list, no fixture that already contains the answer.
- The measurement is **wire-observed**: per-turn usage from the host, plus the tool calls and their output sizes as the
  host reported them.
- A saving is only claimed when the same task, the same host, the same model and the same settings produce fewer
  round trips or fewer model-visible characters in the HookBrake arm, at equal task success.
- Anything else is reported as unmeasured. Provider requests stay unknown unless the host reports them.

## Status

T1 and T2 are built as fixtures in `src/hookbrake/bench_adaptive.py` with tests in
`tests/test_adaptive_tasks.py`; T3 and T4 are still specifications. Building fixtures is offline work and proceeds. **Measuring them is not**: it needs a
live host session, which needs an authorised scope, which this programme does not have today. Nothing here should be
described as a result until that happens.
