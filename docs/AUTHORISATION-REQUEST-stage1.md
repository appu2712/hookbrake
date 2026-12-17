# Authorisation request: one session, one question

**What I am asking for:** one live session, to answer one question.

**The question:** does the host load HookBrake's MCP server and put its tools where the model reads them?

**Why this one first:** it is the host half of your own precondition 1, and every later stage stands on it. If the answer is
no, that route does not exist on this host, and that is worth knowing before anything else is built on it.

**What would run:** one session on the frozen plan - canary first, the pinned model, the existing cap and stop gates, one
MCP registration for `hookbrake mcp` and nothing else changed. The stream is then inspected for one thing: the host's own
`init` tool inventory, compared against the sixty tools already recorded in the freeze. The server half is already proven
offline; this is the half we cannot test without you.

**Cost:** one session, a few thousand tokens, against a weekly allowance of which more than nine tenths remains.

**Pass:** our tool names appear in the inventory. Reachability is proven and precondition 1 is met.

**Fail:** the inventory is unchanged. The route does not exist on this host, which is a result, not a setback - and it costs
one session to know rather than a programme to discover.

**What it cannot tell you:** anything about adoption, anything about benefit, anything about a second host, and nothing
about provider requests or billing, which the host does not report.

**If it passes, the two stages that follow are:**

- **Adoption, two sessions:** with the tool present, does the model call it when the task makes it useful but not required.
- **Turn count, four sessions:** this is where the fix we made tonight gets tested. Our own hook was charging three turns a
  session by rewriting every command and telling the model so, which sent it off inspecting its own tooling; the rewrite is
  gone, and the replay proves the notice cannot appear. That stage measures whether the turns actually fall.

Approve stage 1 alone if you prefer, or all three. Nothing runs until you say which.
