# P09: which host in reach can replace what the model reads for a tool result

The question, in Main's words: does a host in reach let something replace what the model reads for a tool result.
Answered from each host's own contract, not from documentation summaries. **Codex CLI cannot. Claude Code can.**

## Codex CLI 0.177.4 - cannot

Evidence is the host's own generated schema, `codex app-server generate-json-schema --experimental`, produced on this box:

    HookOutputEntryKind = ["warning", "stop", "feedback", "context", "error"]

A postToolUse hook can warn, stop, feed back, add context or error. There is no entry kind that carries a replacement
result, and no property anywhere in the schema for one. This matches the measured behaviour recorded on 14 December: a
119,836-character MCP tool result reached the model untouched, ratio 0.9984.

Consequence, and it is the reason stage 2 of the canary could not decide: on this host the optimisation arm cannot
change what the model reads, so no run count produces a saving.

## Claude Code 2.1.348 - can

Evidence is the host's own binary, read from the installed package (`@anthropic-ai/claude-code`, no account needed to
install or to read it). The hook contract strings inside it are unambiguous:

- `updatedToolOutput` - "Replaces the tool output before it is sent to the model".
- `updatedMCPToolOutput` - "Replaces the output for MCP tools only. Prefer updatedToolOutput, which works for all tools".
- And a validation path for the replacement: a PostToolUse hook returning `updatedToolOutput` that does not match the
  output's shape is refused with "using original output" rather than being passed through.

So Claude Code exposes exactly the mechanism HookBrake needs, for all tools, with a shape check that fails safe to the
original.

## What this does not establish

Reading a binary's contract is not the same as running it. Three things remain open and need his account or a
measurement:

1. Whether a hook returning `updatedToolOutput` is accepted in a real session, and whether the model's next turn
   actually sees the replacement. The strings say yes; only a run proves it.
2. Whether the hook needs an enabling flag or a trust acknowledgement, the way Codex needs `--trust` before it loads
   project configuration. Stage 2's first void is the cautionary tale: assuming a hook loaded is not the same as
   knowing.
3. What the hook's own latency and failure modes are when the replacement is refused.

Any run on this host needs his Claude account, so it cannot be planned as though it were free.
