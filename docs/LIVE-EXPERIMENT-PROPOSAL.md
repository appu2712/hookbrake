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

## Why it is staged this way

Each stage answers a question the next stage assumes, and each stage's failure is a result rather than a reason to spend
more. That is the difference between an experiment and a fishing trip, and it is what the eight preconditions were for.
