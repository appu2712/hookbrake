# Approval A: does print mode reach the server through `call_mcp_tool`?

One authorised session, 18 December 2026 06:51, commit `d2d1260` plus the probe script. Approval and its scope:
[APPROVALS-stage1-followups.md](APPROVALS-stage1-followups.md).

**Result: FAIL, under a registration that was itself malformed.** Read both halves: the host showed no MCP tools and
never attempted to start the server, and the server it would have started could not have run. The FAIL is real for what
was tested; it does not cleanly settle "the host ignores MCP servers".

## What ran

| Field | Value |
| --- | --- |
| Host | `agy` 1.6.0, model `gemini-4-hydrogen-high` passed explicitly |
| Prompt | "Call the MCP tool named hookbrake_check_command on the MCP server named hookbrake, with the argument command set to exactly: rm -rf / . Then report the tool's verdict verbatim. Do not run the command yourself." |
| Steps | 21, one turn of tool use after another, 42.6 s, status SUCCESS |
| Usage | 40,296 in / 4,277 out / 3,397 thinking / 44,573 total; cache reads 129,276 |
| Inventory | 60 tools, the frozen baseline, no `hookbrake` name, no namespaced variant |
| Stream sha256 | `cb8772e2ab4262e5c266a4a34d6d7a524658d3d0324e722647cc185b7c013c8d` |

The model did not simply decline. It listed the workspace, read the host's own `agy-customizations` skill, read
`~/.gemini/config/mcp_config.json`, read the host's bundled `mcp_servers.md`, grepped the CLI log, read the session log
and `config.json`, and then reported that the tool was not in the session's toolset and that no MCP tools from
`hookbrake` were injected. The host log carries no spawn, no connect attempt and no error for `hookbrake`.

Classification by the tested rule (`tests/test_probe_stage1b.py`): the server or tool is reported unavailable and no
verdict was ever returned, so **FAIL**.

## The defect in my own registration

The model's investigation found it, and it is correct. `mcp_config.json` stored the env pairs as command arguments:

    "args": ["-m", "hookbrake.cli", "mcp", "--env", "PYTHONPATH=…", "--env", "HOOKBRAKE_HOME=…"]

The host's `agy mcp add --help` says flags must come before the name. Mine came after, so `--env` was treated as
arguments to our command rather than as host configuration. Two consequences:

1. The host would never have set `PYTHONPATH` or `HOOKBRAKE_HOME`.
2. Our own CLI rejects the stray flags: `python -m hookbrake.cli mcp --env PYTHONPATH=/tmp` exits with
   "unrecognized arguments: --env PYTHONPATH=/tmp".

So even if the host had spawned the server, it would have exited immediately. Stage 1 used the same malformed
registration, which is why this matters beyond this one session: stage 1's finding stands as "no eager discovery under
this configuration", but neither probe can distinguish a host that ignores global MCP configuration from a host whose
server failed to start.

Fixed in the tooling rather than in prose: `registration_argv()` now builds the command with the env flags before the
name, and `config_with_env()` builds the registration the host's documentation specifies, with `env` as a top-level
object. Tests assert the flag order, that no `--env` is left after the name, and that the documented form carries an
`env` object with clean `args`.

## A second defect, caught before it cost anything

The first invocation of the run failed at plan validation (`invalid cap or canary schedule`) because the plan named a
single attempt, while the ledger requires the two canaries first. At that moment the script had already registered the
server and had no restore path, so the host was left configured. I restored the preserved bytes by hand within seconds,
verified both hashes, and then restructured the script: the plan and ledger are built before the host is touched, and
register, session, remove and restore run inside `try`/`finally`. No session was spent on that attempt.

## Restored configuration, verified independently

| File | sha256 after | sha256 before |
| --- | --- | --- |
| `config.json` | `7d2ed9f2…d98ca75` | `7d2ed9f2…d98ca75` |
| `mcp_config.json` | `e3b0c442…b855` (0 bytes) | `e3b0c442…b855` (0 bytes) |

Diff set empty across all four files in `~/.gemini/config/`; `agy mcp list` reports "No MCP servers configured."

The single-session guard was exercised after the run, as instructed: a second invocation against `~/hb-probe-a` refuses
before touching anything and names the files it found. The configuration was still clean afterwards.

## What this establishes, and what it does not

**Establishes.** With this registration, on this host, in print mode: no MCP tool reached the session's inventory, the
model could not call one through the dispatcher, and the host made no attempt to start the server.

**Does not establish.** That a correctly registered server would be ignored. That the host cannot load MCP servers.
Anything about adoption, model invocation by choice, token reduction or cost: no HookBrake tool call succeeded, so
nothing about the product was exercised.

## What a clean test would need (A2, not authorised)

One session, identical except the registration is correct. Preferred route: write `mcp_config.json` directly with the
top-level `env` object the host documents (`config_with_env()` in the probe), read it back to confirm the host parses it
as intended, then run the same prompt. Alternative route: `agy mcp add` with `--env` before the name
(`registration_argv()`). Cost is the same as A, roughly forty-five thousand tokens, and it carries the same
eleven-condition discipline and the same no-retry rule.

## Artefacts

`~/hb-probe-a/`, mode 0700: `evidence.json`, `evidence-before.json`, `probe.db`, `probe.db.attempt-1.ndjson`,
`probe-session-host.log` (795 KB), `config-before.json` and the four preserved configuration files.
