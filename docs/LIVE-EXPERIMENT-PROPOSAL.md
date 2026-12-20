# The smallest informative live experiment

Precondition 7. This is a proposal, not a run. The live comparison is stopped, and nothing here spends anything until it
is authorised.

The directive asks for the smallest experiment that can distinguish three failures: the mechanism is not reachable, it is
reachable but not adopted, or it is adopted and produces no measurable benefit. Those are different questions and they need
different evidence, so the experiment is staged and stops at the first stage that fails.

## Stage 1 — reachability (one session)

**Question:** does the host load our MCP server and put its tools on the surface the model reads?

**Method:** one session, pinned model, frozen commit, workspace with nothing but a prompt. The host's configuration gains a
single MCP registration for `hookbrake mcp`. Nothing else changes. Read the `init` event from the stream and compare its
tool inventory with the sixty-tool inventory already recorded in `freeze.json`.

- **Pass:** the inventory contains our tool names. Reachability is proven, and the precondition is met.
- **Fail:** the inventory is unchanged. Reachability is disproven for this host and this registration route, which is a
  result, not a setback: it means the route the supervisor asked us to prove does not exist here.

Cost: one session, a few thousand tokens. It is the cheapest question in the programme and the one that gates the rest.

## Stage 1b — turn count with the wrapper removed (two pairs)

**Question:** now that the argument-rewriting wrapper is gone, does the hookbrake arm stop paying for it?

**Why this sits beside reachability rather than behind it:** the archived comparison found a self-inflicted three-turn
penalty per session, larger than anything the mechanism was there to save. That is the change most likely to produce a
measurable difference tonight, and the experiment should be organised around the thing we have actually fixed.

**Method:** the same task as the archived pairs, two pairs, both arms, with the current commit. Turns from
`agent_response` steps, notices from the tool outputs (`interactions`), tokens from the terminal result event.

- **Pass:** no `run_command` output carries a changed-arguments notice in either arm, and the hookbrake arm's turn count is
  no longer above the native arm's in either pair.
- **Fail:** the notice is gone and the turns are still higher. That would mean the extra turns were not the wrapper after
  all, and the trace work would have to start again from the new streams.

Cost: four sessions.

## Gate on stage 2 (added 2026-12-17, after the stage 1 probe)

Stage 2 assumes the tool is present in both arms. The stage 1 probe found it is not: on `agy` 1.6.0 in print mode, a
registered server did not appear in the session's tool inventory at all (see [STAGE1-PROBE.md](STAGE1-PROBE.md)).
Running stage 2 on this host would count zero calls and measure the discovery gap, not adoption. Settle delivery
first, either by testing the host's `call_mcp_tool` dispatch path or by running stage 2 on a host where the tool is
known to reach the toolset.

## Result of the turn-count stage (18 December, four sessions)

Run at `5f83ab4`, two pairs, both arms: the turns are still higher, and the notice is still there, reduced from
7/6/5 occurrences to 5/4, so the stage's premise did not hold and this is not its clean fail condition. Pair 1
(masked-second-defect): native 7 turns / 30,406 tokens, hookbrake 11 turns / 49,913. Pair 2 (measure-then-change):
native 6 turns / 25,602, hookbrake 7 turns / 30,391. The turn-by-turn reading is in
[TURN-TRACE.md](TURN-TRACE.md); full record: [TURNCOUNT-RESULT.md](TURNCOUNT-RESULT.md).

So the wrapper penalty was real and is fixed, but it was not the whole gap. The next step is a fresh trace rather than
a new theory. Stage 2 remains gated on delivery and unauthorised.

## Stage 2 — adoption (two sessions)

**Question:** when the tool is present, does the model use it?

**Method:** two sessions on the same task, both with the tool registered. The task is one where the tool's answer is
genuinely useful but not required, so a voluntary choice is observable. Count `hookbrake_ask` and `hookbrake_retrieve`
calls in the stream with `hookbrake.interactions`.

- **Adopted:** at least one call in each session. Record the call's position in the sequence, what it replaced, and
  whether the answer was used.
- **Not adopted:** zero calls. That is the second failure mode, and it is worth knowing before any benefit work: a
  mechanism nobody calls cannot save anything, and the fix is discoverability rather than efficiency.

Cost: two sessions.

## Stage 3 — benefit (four sessions, two pairs)

**Question:** with adoption established, does it produce a measurable difference?

**Method:** the same task and model, two pairs, one arm with the tool and one without. Tokens from the terminal result
event, turns from `agent_response` steps, tool calls and repeats from `interactions`, all recorded separately per
`docs/ACCOUNTING.md`.

Two pairs cannot estimate an effect. It can show a direction large enough to be worth a bigger run, and that is the most
this stage is allowed to claim.

## What this cannot conclude

- Nothing about any other task family. T1 to T4 are four fixtures, not a population.
- Nothing about provider requests or billing: the host does not report them, so they stay unknown.
- Nothing about a model other than the pinned one, since the host does not report which model served a session.
- Nothing about adoption under a different prompt, tool description or position in the tool list. Discoverability is the
  most likely cause of non-adoption and the least understood part of this design.

## Open question — the Codex path

The same argument rewriting exists on the Codex adapter and has deliberately not been changed. There is no Codex trace
showing that its host reports the substitution to the model, and a mechanism edit made for consistency rather than evidence
is the same error in reverse. Settling it needs one Codex session whose stream contains a `run_command` step: if the tool
output carries a changed-arguments notice, the rewrite is costing the same turns there and should go; if it does not, there
is nothing to fix. Until that trace exists, the question is open and recorded rather than missed.

## Why it is staged this way

Each stage answers a question the next stage assumes, and each stage's failure is a result rather than a reason to spend
more. That is the difference between an experiment and a fishing trip, and it is what the eight preconditions were for.
