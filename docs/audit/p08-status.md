# P08 status: local computation and execution efficiency

Sixth directive, 15 Dec 2026. **Gate not met, and it cannot be met yet: there is no implementation to gate.**

## What exists

Nothing in the wrapper's path. `harness.FEATURE_SWITCHES` records it as it is:

    "efficiency": "unwired",   # no switch and no wrapper call site at this commit

The evidence for that, checked rather than assumed:

- No module under `src/hookbrake/` implements a typed local query engine: no `select`/`filter`/`group-by` operation set
  over artifacts, no declarative request object, no answer recomputation.
- The only occurrences of "efficiency" in `src/` are the harness arm table and the arm's name.
- `bench_tasks` and `run_bench` can run an arm called `execution-efficiency`, and it resolves to the same settings as
  `hookbrake` apart from the label, because the feature it declares is unwired. The arm-differentiation work records
  that honestly: `settings_for_arm` puts `efficiency` in `unwired`, and `arm_signature` includes it, so the arm is
  visibly a label rather than a mechanism.

## What the directive asks for, and what a first implementation would have to be

Narrow typed contracts, whitelisted operations, no shell, no eval, no arbitrary SQL; deterministic ordering, explicit
null and numeric semantics, pagination with a total or an explicit unknown; provenance on every answer; and answers
recomputed independently in tests. Output is the requested fact, not a shorter log. And the schema cost is charged:
a tool that spends more context explaining itself than it saves has lost.

## Why it is not started rather than half-started

Two reasons, both recorded rather than hidden:

1. Every mechanism that has been built today and measured has lost to the simpler alternative on the fixtures that
   matter (the index loses 2,746 to 1,399 characters; the four renderers were one renderer). A local query engine is
   the mechanism most likely to repeat that, because its benefit is one avoided round trip, which only exists when the
   agent would otherwise have made that round trip.
2. Its honest evaluation needs a live host to show the avoided call, and the live harness is BLOCKED. Offline, the
   best that can be shown is that the answer is correct, which is necessary and not sufficient.

## What would close it

- A typed request object and a whitelisted operation set over artifacts and source snapshots, with tests that
  recompute every answer independently (the offline half, doable now).
- A fixture family where the agent's alternative is a known multi-call sequence, so the avoided calls are countable
  offline as a counterfactual, clearly labelled as modelled and not measured.
- A live ablation, which stays BLOCKED until a host is reachable.
