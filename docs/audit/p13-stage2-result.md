# Stage 2: a cohort that cannot decide, and why

Run 16 Dec 2026, 12:14-12:21 IST, Codex CLI 0.177.4. Twenty runs were authorised: five tasks, native and compaction,
two repeats, hard stop at 3.3M tokens. **The comparison cannot decide a saving, and the reason is the host, not the
statistics.**

## What happened, in order

1. **Four runs were void before the set began.** The first harness prompt named the task ("Run the task and report the
   result: debug-large-test-log"), and the agent tried to execute a command of that name. It does not exist. Those four
   runs cost 325,141 tokens and measured an agent looking for a missing command. Void, kept in
   `runs-stage2-INVALID-harness.json`.
2. **The twenty-run set then produced tool output byte-identical between the two arms in 19 of 20 runs** - 25,521
   characters in both arms on `explore-build-log`, 53,485 on `debug-large-test-log`, 119 on `short-output`, 417 on
   `small-decisive-error`. A compaction arm that never changes the output is not an arm.
3. **The cause is recorded in the host's own stderr**: `configuration is disabled. Run codex exec --trust to allow
   project configuration`. Project hooks in `.codex/hooks.json` are not loaded by `codex exec` without it, so the hook
   never ran. The 592,771 tokens spent on those twenty runs bought a comparison between native and native.
4. **With `--enable hooks --trust --dangerously-bypass-hook-trust`, the hook does run** - the event stream shows
   HookBrake's own hook command executing - and that exposed the second problem: the "tool output" this harness was
   measuring in the compaction arm was the hook's own invocation output, not the task's output. The two are different
   items in the event stream and the harness conflated them.
5. **And the decisive constraint was already recorded on 14 December**: on this host the postToolUse hook *sees* the tool
   result but has no field that replaces it (the app-server schema has warning, stop, feedback, context, error and no
   replacement field; measured then, a 119,836-character result reached the model untouched, ratio 0.9984). A hook that
   cannot replace the result cannot reduce what the model reads.

## What this means

On Codex CLI 0.177.4, HookBrake cannot change the tool output the model sees through hooks. So a hook-arm comparison on
this host cannot produce a saving, whatever the run count or the statistics. The optimisation path that can change what
the model sees is the wrapper, and `codex exec` cannot be wrapped without changing the invocation - which would change
the thing being measured.

This is a host-adapter finding, and it belongs to P09 rather than P13. It also matches the recorded 14 December result
rather than contradicting it.

## Spend

| batch | runs | tokens | verdict |
| --- | --- | --- | --- |
| void pilot (wrong prompt) | 4 | 325,141 | void |
| twenty-run set without hook trust | 20 | 592,771 | void: both arms identical |
| second set with trust, grading fixed | 8 | 222,497 | void: harness measured hook invocations, not tool output |
| diagnostic runs establishing the above | 3 | ~92,000 | evidence |

Total about **1.23M of the 3.3M authorised**. Nothing further was run.

## The honest verdict

**Cannot decide.** Not a failure of the product's optimisation, and not a pass: the experiment could not be run on this
host, because the host does not offer the mechanism the experiment needs.

## What would decide it

A host whose documented hook surface can replace a tool result - Claude Code's PostToolUse is the candidate, and its
replacement capability is recorded as unverified - or the wrapper path with a host that accepts a wrapped invocation.
Both are P09 work, and both need their own authorisation.

## Spent and void: the record, so the number never drifts into a result

| batch | runs | provider tokens | why it is void |
| --- | --- | --- | --- |
| first pilot, wrong prompt | 4 | 325,141 | the agent was asked to run a command named after the task, which does not exist |
| authorised set, hooks not loaded | 20 | 592,771 | `codex exec` disables project configuration without `--trust`, so the optimisation arm was native |
| second set with trust | 8 | 222,497 | the harness recorded the hook's own invocation as the tool output |
| diagnostics (trust check, hook-enable check) | 3 | 92,000 | evidence for the finding, not a comparison |
| **total** | **35** | **1,232,409** | **nothing here is a saving, and nothing here is a product failure** |

None of these runs may be cited as a result, a baseline, or a fixture. They are the cost of discovering that the host
cannot do the thing the experiment needed.

## The two invariants that came out of it (`src/hookbrake/canary_guards.py`)

Both are now code, with tests, so the next run cannot repeat either mistake:

- **`hook_loaded`** - a non-native run is invalid unless the event stream shows the hook executing. Absence is a failed
  canary, not a quiet arm.
- **`task_output`** - the compared output is the one produced by the task's own command. A hook invocation is refused by
  name, and two executions of the task command are ambiguous rather than averaged.
- **`arms_differ`** - if the optimisation arm's output is byte-identical to native's, the set stops at that run. That
  check would have stopped stage 2 at run one instead of run nineteen.
