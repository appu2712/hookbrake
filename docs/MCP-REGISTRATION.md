# Registering HookBrake's MCP server in a host, reversibly

`hookbrake mcp` is advisory (see [MCP.md](MCP.md)). Getting a host to load it is three separate questions, and
answering one of them does not answer the others:

1. **Registration.** Does the host's configuration name our server, and does it survive a restart?
2. **Permission.** Does the host's permission layer allow this one tool without opening every tool the server offers?
3. **Delivery.** Does the model actually see the tool, with its schema, on the surface it reads tools from?

A rehearsal can settle (1) and (2) offline. Only a live, authorised session settles (3).

## Offline rehearsal against Antigravity (agy 1.5.32)

    python tools/rehearse_agy_mcp.py --agy /path/to/agy

The script creates a disposable home, excludes ambient credentials, and invokes only `--version`,
`mcp add/list/remove`, and `--settings <json> mcp list`. It never calls a provider, never touches a signed-in account,
and refuses any other subcommand, so the routine cannot become a login or a headless launch by accident.

Three scenarios run against the real binary: no configuration file, a zero-byte file, and an existing unrelated
server. What it establishes, on the installed 1.5.32:

| Finding | Result |
| --- | --- |
| A `mcp(hookbrake/hookbrake_ask)` rule in the `permissions.allow` settings shape | accepted by the CLI's validator |
| The same settings shape carrying `mcpServers` (a session-only registration) | refused; the CLI only accepts permissions there |
| `agy mcp add` registering one server | unrelated servers preserved |
| `agy mcp remove` alone | **does not restore the original file** |

The last row is the one that matters for anyone planning a reversible experiment. Removal cleared our server
semantically every time, but the bytes were rewritten: an absent file and a zero-byte file both came back as a 23-byte
empty JSON document, and an existing configuration was reserialised. A mechanism whose rollback is "run the CLI's
remove" therefore leaves a changed file behind, and a hash comparison of before and after will not match.

The rehearsal's own rollback is an atomic scratch write of the original bytes with the original mode, or an unlink when
the file did not exist, followed by a byte-and-mode comparison that raises if the result differs. It also refuses to run
at all if the target configuration already contains a registration under our name, before writing anything.

What the rehearsal does **not** establish: that a registered server's tools reach the model, that the scoped rule
permits a call rather than merely parsing, or that removal leaves an account's other settings untouched in a real home.
Registration, permission and delivery stay separate claims.

## Host survey (first-party documentation, 17 December 2026)

Documentation only, nothing installed, no account touched. The detail and per-claim URLs are in the survey kept with
the programme evidence; the shape of the finding:

- **Claude Code.** MCP tools are first-class and individually named `mcp__<server>__<tool>`, but their schemas are
  deferred behind tool search by default, with documented switches out (`ENABLE_TOOL_SEARCH=false`, or a server-level
  `alwaysLoad`). `--mcp-config` takes a JSON file or inline string and `--strict-mcp-config` loads only those, skipping
  project and user servers with nothing written to disk. That is registration with no state to roll back.
- **Codex.** Tools are individually addressable with per-tool allow lists and output budgets, but the documentation
  never says which of the model-facing surfaces a newly registered server lands on. Do not build a revision on it
  without dumping the real tool array from an authorised run.
- **Cursor.** `cursor.com/docs` and `docs.cursor.com` now serve Grok Build, the successor product after the 2026
  acquisition and 30 November 2026 rebrand. It still reads `.cursor/mcp.json` and documents first-class namespaced
  tools, but a plan that pins "Cursor" is pinning a renamed product.

Three things documentation cannot settle and a live session must: which surface a new server lands on, what approval
does when no human is present, and whether usage numbers from different hosts are comparable at all (Codex reports per
turn, Claude Code reports cumulative conversation cost, and the Grok CLI's usage fields are undocumented).

## Legacy harness entry points are archival

`tools/p13_canary.py`, `tools/p13_multistep.py` and `tools/p13_multistep_canary.py` predate the durable ledger and have
no reservation step. Their live functions now refuse before they can build a command
(`hookbrake.pilot.live_invocation_refused`); their planning and dry-run paths still work and their recorded evidence is
untouched. The only route that reserves before a transport is reached, archives the raw stream and reconciles it is
`hookbrake.pilot.Ledger.dispatch`. A Python guard cannot stop someone running a host binary by hand, and it does not
pretend to; it removes the second in-tree path to a provider.

## Live result: Antigravity 1.6.0, print mode (stage 1, 2026-12-17)

Full evidence and reproduction: [STAGE1-PROBE.md](STAGE1-PROBE.md). One authorised session, commit `797b12d`.

| Question | Answer on this host |
| --- | --- |
| 1. Registration | **Yes.** `agy mcp add` exit 0, `mcp list` shows the server enabled with the exact command and env, and the only file changed is `~/.gemini/config/mcp_config.json`. |
| 2. Permission | **Not exercised.** The session ran with `--dangerously-skip-permissions`, so the permission layer could not have gated the tool. Untested rather than answered. |
| 3. Delivery | **No.** The session's `init.tools` is the 60-tool baseline, unchanged in both directions, with no `hookbrake` name and no namespaced variant. The host log shows no attempt to start the server. |

The registration is not the problem, and neither is permission. On this configuration the tools never reach the
toolset. Two paths stay untested, both of which need authorisation that stage 1 did not carry: invoking the host's
built-in `call_mcp_tool` dispatcher (`serverName: hookbrake`), and an `agy acp` startup, which loads MCP servers
without a model call and would show a spawn in its log for no quota.

Consequence for the plan: stage 2 (adoption) presumes the tool is present. On this host and this configuration it is
not, so a stage 2 run here would measure zero calls and prove nothing about HookBrake.
