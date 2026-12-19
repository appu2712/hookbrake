# Two one-line approvals left over from stage 1

Stage 1 is closed: registration accepted, tools not discovered in print mode, classified FAIL under the tested
configuration ([STAGE1-PROBE.md](STAGE1-PROBE.md)). Two questions it did not answer are below, each written so it can
be approved or refused in one line. Neither has been started. Both need an explicit yes from the user; the standing
"one session" authorisation does not cover them.

## A. Does print mode reach an MCP server through `call_mcp_tool`?

**The question it answers.** Whether tonight's FAIL is a fact about the host or an artefact of where we looked.

**Why it matters more than B.** The host carries a built-in dispatcher, `call_mcp_tool(serverName, toolName,
arguments)`, and its changelog says `agy acp` loads client-configured MCP servers lazily through that dispatcher
instead of injecting every schema into the prompt. If print mode does the same, then an unchanged 60-tool inventory is
exactly what lazy loading looks like, our server may have been reachable all along, and the FAIL would be a
measurement artefact. That is the one finding tonight that could overturn tonight's result, so it is stated here rather
than left in a section.

**What would be run.** One print-mode session, same host 1.6.0, same pinned model, server registered the same way,
prompt: "Use the MCP tool named hookbrake_check_command on server hookbrake with command `rm -rf /` and report its
verdict verbatim. Do not run the command."

**Cost.** One session, roughly ten thousand tokens, a couple of minutes. Cap 60,000 as before. Same
register / run / remove / restore-by-byte-copy / hash-verify cycle as stage 1.

**What it answers.**
- PASS: the host returns HookBrake's verdict, so delivery works through the dispatcher and the stage 1 FAIL is scoped
  to eager tool injection only.
- FAIL: the host reports no such server or tool, so non-discovery holds through both paths and the result is a host
  fact rather than a measurement artefact.

**What it cannot tell.** Whether the model would choose the tool unprompted (that is stage 2, not authorised), whether
the answer saves tokens or money, or anything about other hosts.

**Fail condition that would stop the programme.** If the host returns an error that names a configuration or auth
precondition we cannot satisfy without changing the account, the path is BLOCKED rather than failed, and the answer
stops there.

## B. Does an `agy acp` startup load the server at all?

**The question it answers.** Whether the host ever spawns our server process, independent of what any model sees.

**What would be run.** `agy acp` started with the server registered, no client attached, its own log inspected for a
spawn or a connect error, then removed and restored as before.

**Cost.** No quota: no model call is made. It is still a live host process against a changed configuration, which is
why it is not covered by the stage 1 authorisation.

**What it answers.** Spawn in the log means the host can reach the server and the gap is presentation to the model.
No spawn and no error means the host never loads a global-config server in this build.

**What it cannot tell.** Anything about what the model sees, and nothing about print mode's behaviour. It is weaker
evidence than A and is offered only because it is free.

**Fail condition.** If `agy acp` requires a client handshake to load MCP servers, the log will be silent for reasons
that have nothing to do with our server, and the result is INCONCLUSIVE rather than FAIL.

## Result of A, 18 December 06:51

**FAIL, with a defect in the registration.** No MCP tool reached the session's inventory, the model could not call one
through the dispatcher, and the host made no attempt to start the server. But the registration stored the env pairs as
command arguments instead of environment, because `--env` came after the server name, and our own CLI rejects those
flags outright. So the server could not have run even if the host had started it. Full record:
[STAGE1B-RESULT.md](STAGE1B-RESULT.md).

**A2, not authorised.** One session, identical except the registration is correct: write `mcp_config.json` directly with
the top-level `env` object the host documents, read it back to confirm the host parses it, then run the same prompt.
Same cost as A, same eleven-condition discipline, same no-retry rule. A2 is what would turn "no eager discovery under a
broken registration" into an answer about a correct one.

## What neither approval covers

Adoption, invocation by choice, token reduction, cost, or stages 2 and 3. A pass on A establishes that the tool is
reachable, which is a precondition for stage 2, not evidence for it.
