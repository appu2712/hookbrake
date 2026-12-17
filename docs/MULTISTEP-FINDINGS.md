# Multi-step round-trip reduction: what the measurements actually say

This note records a negative result and the design rule that follows from it. It exists because two earlier attempts at
this failed the same way, and the third attempt failed differently and more usefully.

## What was measured

Both arms were executed, not modelled. The native arm runs the commands a competent agent would run - search first,
chain what can be chained into one shell call, read back only what the search pointed at - and the characters counted
are the ones a model would have to read. The local arm is one `ask` call.

| Fixture | Native (chained) | Local | Saving |
| --- | --- | --- | --- |
| wide-trace-cause | 1 call, 343 chars, answered | 1 call, 668 chars, answered | **-325 chars, 0 calls** |
| lockfile-contradiction | 1 call, 100 chars, answered | 1 call, 254 chars, answered | **-154 chars, 0 calls** |

`python tools/e2e_compare.py` reproduces this; `python tools/obstruction_audit.py --measured` prints it beside each
fixture's declared obstruction.

## Why the declared obstruction did not survive

Both fixtures declared the same kind of obstruction: certainty requires reading a lot, because the decisive fact is one
line among thousands and plausible decoys look correct. That is true of a reader. It is not true of a competent agent,
which searches instead of reading. Search does not sample: `grep -n 'upstream timeout after 0s'` returns the one trace
line, and the chain from there is two more short commands. Volume that a search can skip is not a cost.

So the audit's volume criterion measured the wrong thing, and the audit now reports the measured saving next to the
declared obstruction rather than accepting the declaration on its own.

## The design rule that follows

A multi-step fixture can only show a round-trip reduction if the obstruction is something search cannot narrow:

1. the decisive fact is a **computed property** (an aggregate, a ratio, a transitive closure) that no single grep
   output contains, and
2. the **output the native path must read to reach it** is large or arrives in several parts, so the model pays to read
   it even when the computation itself is one call, or
3. the decisive content cannot be **named in advance**, so a chain cannot be written before the previous result is seen.

A fixture that satisfies only (1) does not qualify: a competent agent writes a one-line script and reads a small result,
which is exactly what the local engine does.

## The hypothesis this leaves

If a bash-capable agent can compute anything the local engine can, then in a shell-capable host the local engine's
advantage is not round trips at all - it is the same advantage compaction has, namely keeping a large result out of the
model's context. The round-trip advantage should appear only where the agent has **no shell**: a host whose tools are a
mediated surface, where one call replaces several mediated calls that cannot be chained.

That is a testable claim, and it changes what the adoption experiment is for. It cannot be settled from documentation:
it needs a live host session to see whether the model can chain mediated calls, which is exactly the authorization this
programme does not have. Until then it stays a hypothesis, and no reduction is claimed for either task family.

## Why a third fixture would lose the same way

The two measurements above are not bad luck; the result is structural for a shell-capable host. For any question the
local engine can answer deterministically, a competent agent can write a one-line script that computes the same thing
and prints exactly the answer it needs. The model reads one result either way, and the script's result is often smaller
than the engine's rendered answer because the agent chooses the output shape and the engine cannot.

The three cases where that stops being true are worth stating precisely, because they are the only places a round-trip
claim can be made honestly:

1. **The agent has no shell.** On a mediated tool surface, calls cannot be chained, so one call that answers a question
   replaces several calls that cannot be combined. This is the Antigravity case, and it is unverified here.
2. **The data is outside the agent's reach.** If the index covers files the host sandbox will not let the agent read,
   the engine can answer where a script cannot run. Nothing in this programme has established such a boundary.
3. **The computation needs state that outlives one call.** An index built once can answer repeated questions without
   rescanning, but the agent can also write a script that rescans cheaply, so the saving is wall time, not round trips,
   and only on corpora large enough for the rescan to hurt.

None of the three is a round-trip saving in the family these fixtures belong to. The honest conclusion for item 4 is
therefore narrower than the directive assumed: in a shell-capable host, this product's measured saving is the one
already established for compaction - large tool output kept out of the model's context - and the round-trip saving is a
hypothesis about mediated surfaces, not a result.
