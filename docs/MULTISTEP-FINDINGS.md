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
