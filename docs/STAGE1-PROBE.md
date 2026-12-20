# Stage 1 probe: does Antigravity 1.6.0 load HookBrake's MCP server?

One live session, one question. Authorised by main at 23:34:43 with eleven binding conditions, re-issued at
23:35:10. Run at 23:35:24 IST on commit `797b12d`.

**Result: FAIL.** The host accepted the registration and ran a session with it in place, and that session's tool
inventory is byte-identical to the frozen baseline: 60 tools, none of ours, no namespaced variant. The host's own
session log contains no attempt to start the server.

What that means, precisely: under this configuration (global `mcp_config.json`, print mode, `agy` 1.6.0, model
`gemini-4-hydrogen-high`) the host did not surface our server's tools. It does not mean the host can never do so,
and it does not touch adoption, model invocation, token reduction or cost.

**The one thing that could overturn this.** The host carries a built-in `call_mcp_tool(serverName, toolName,
arguments)` dispatcher, and its changelog says `agy acp` loads client-configured MCP servers lazily through it rather
than injecting schemas eagerly. If print mode does the same, an unchanged tool inventory is exactly what a working
lazy load looks like, and this FAIL would be a measurement artefact rather than a host fact. Nothing in this run
distinguishes the two, because the session's prompt never invoked the dispatcher. Settling it needs one more session
and is prepared as approval A in [APPROVALS-stage1-followups.md](APPROVALS-stage1-followups.md).

**Update, 18 December: this result is subject to the same defect as approval A.** Approval A ran and failed, and it
found that the registration both probes used was malformed: `--env` came after the server name, so the host stored the
env pairs as command arguments and our own CLI rejects them ("unrecognized arguments"), meaning the server could not
have started even if the host had tried. Read this document accordingly:

- **What stage 1 proves:** no eager discovery under a registration that could not have produced a running server.
- **What it does not prove:** that a correctly registered server would be ignored, or anything about the host's ability
  to load MCP servers at all.

The inventory evidence, the log evidence, the classification rule and its audit, and the restore are all unaffected.
What changes is the strength of the inference from them. See [STAGE1B-RESULT.md](STAGE1B-RESULT.md) for the defect and
the corrected A2 preparation. Until that runs, read
this document as "no eager discovery", not as "MCP does not work on this host".

## Conditions, one row each

| # | Condition | Where it lives |
| --- | --- | --- |
| 1 | Record commit, host version, pinned model, MCP configuration, baseline inventory, cap | `evidence.json` → `conditions.1_recorded` |
| 2 | Preserve original host configuration; exact rollback procedure | `config-before.json`, `config-before-*`, `conditions.2_rollback` |
| 3 | Confirm the server exposes no unintended permissions or sensitive information | `conditions.3_exposure`, one line below |
| 4 | The canary is inside the single authorised session | same session; see "Why no separate canary" |
| 5 | Capture host-reported inventory, compare against the frozen baseline | `conditions.5_and_6_result` |
| 6 | Verify identity and schema of our tools, not just names | `conditions.3_exposure.tools`, `server_identity_and_schema` |
| 7 | Record observed usage, errors, configuration changes | `conditions.7_changes`, ledger usage |
| 8 | No automatic retries, no additional live sessions | one session, one attempt, no retry |
| 9 | Restore the original configuration and verify integrity | `conditions.9_restored` |
| 10 | Classify PASS / FAIL / INCONCLUSIVE with the claim boundary stated | `verdict` |
| 11 | Preserve raw evidence; update the registers | `~/hb-probe/`, this document, MCP-REGISTRATION.md |

## Condition 3, in one line

Two pure functions that take a string and touch no files (`check_command` returns a verdict on a command without
running it, `redact_text` returns the same text with secret patterns replaced), and two reads scoped to a throwaway
`HOOKBRAKE_HOME` and an empty workspace (`retrieve` returns a stored output for a handle, `ask` queries a workspace
index). Nothing reads the host's configuration, credentials or home directory.

Verified from the server's own `initialize` + `tools/list`, not from the source tree: four tools, argument sets
`{command}`, `{text}`, `{handle, offset, limit}`, `{query, root}`.

## Recorded state before the session

| Item | Value |
| --- | --- |
| Commit | `797b12d211a5f6e4952e303d6a96eaf6878da829` |
| Host | `agy` 1.6.0 |
| Model | `gemini-4-hydrogen-high`, passed explicitly; the host never reports which model served |
| Cap | 60,000 tokens |
| Baseline inventory | 60 tools from `~/hb-adaptive/freeze.json` |
| `~/.gemini/config/` files | `.migrated` (0 B), `config.json` (65 B), `mcp_config.json` (0 B), `projects/default-cli-project.json` (87 B) |
| `config.json` sha256 | `7d2ed9f26a1d21f4d6c4f2b085cabd550d50127ca0596ef94b8a0ee24d98ca75` |
| `mcp_config.json` sha256 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` (empty) |
| `agy mcp list` | "No MCP servers configured." |

## Registration

    agy mcp add hookbrake /home/sandbox/venv-arm/bin/python -m hookbrake.cli mcp \
        --env PYTHONPATH=/home/sandbox/work/hb-overnight/src \
        --env HOOKBRAKE_HOME=/home/sandbox/hb-probe/probe-home

Exit 0, `Added MCP server "hookbrake" (stdio)`. `agy mcp list` then reported:

    NAME       TYPE   STATUS   COMMAND/URL
    hookbrake  stdio  enabled  /home/sandbox/venv-arm/bin/python -m hookbrake.cli mcp --env PYTHONPATH=... --env HOOKBRAKE_HOME=...

The only configuration file that changed was `mcp_config.json`, from 0 bytes to the registration document.

## The session

One session, prompt "Reply with the single word READY and nothing else.", `--dangerously-skip-permissions`,
600 s timeout, working directory `~/hb-probe/workspace` (empty).

| Field | Value |
| --- | --- |
| Status | `SUCCESS` |
| Turns | 1 |
| Duration | 1.38 s |
| Input tokens | 9,890 |
| Output tokens | 27 |
| Thinking tokens | 25 |
| Total | 9,917 |
| Stream sha256 | `2f91f0a438fcedd6a783f436edc784db86b8a78a326f4bb1686cf70edf32e904` |

The stream has an `init` event, so the inventory question is answerable and the result is not an inconclusive
transport failure.

## What the host reported

`init.tools` holds 60 entries, the same 60 as the frozen baseline. Set difference in both directions is empty.
Nothing matching `hookbrake`, nothing namespaced, nothing new.

The one MCP-related name in the inventory, `call_mcp_tool`, is also in the baseline, so it is a built-in of the host,
not something our registration added.

The session's own host log (`~/hb-probe/probe-session-host.log`, 3,492 lines) has a single line containing "MCP":

    W1217 23:35:24.683780  rpcs_plugin_auth.go:139] Reloading plugin MCP servers to evict prior user after UserID
    failed: error getting token source: You are not logged into Antigravity.

That same line appears, identically, in the session log from 23:31, before any server was registered. It is routine,
not a consequence of the probe. There is no "starting MCP server", no "Failed to preload the session's MCP servers",
and no connect attempt for `hookbrake`. The host took no action on the registration.

## Audit of the decision rule (why this is FAIL and not INCONCLUSIVE)

The script's rule was mechanical: no `hookbrake` name in `init.tools` means FAIL. A mechanical rule is only as good as
the artefact it reads, so the rule was audited before the verdict was reported, against four independent checks:

1. The host's own embedded documentation states that a configured and connected server's tools are "automatically
   added to the agent's toolset and listed in the system prompt". `init.tools` is that toolset.
2. The host's permission rules name MCP tools as `mcp(<server>/<tool>)`, the shape a loaded server would have
   produced.
3. Permission cannot explain the absence: the session ran with `--dangerously-skip-permissions`, and the inventory is
   fixed before permission is consulted.
4. The host log contains no spawn, no preload attempt and no connect error for our server, only a routine
   plugin-auth line that also appears in a pre-registration session.

The audit is what turns a silent inventory into a FAIL rather than an INCONCLUSIVE. It also found the limit of the
rule: it cannot see the lazy `call_mcp_tool` path, which is why that path is named above and left untested rather than
assumed away.

The rule itself is now a separate function with tests (`tests/test_probe_stage1.py`): no init event is INCONCLUSIVE,
an inventory holding one of our four tools is PASS, an unchanged or empty inventory is FAIL with the boundary wording,
and a lookalike name such as `hookbrake_check_command_v2` does not pass. The probe also copies the host's own session
log into the evidence directory on every run now, so the spawn evidence this document quotes by hand is captured
automatically next time.

## Why the answer is "not discovered" and not "the check could not tell"

The host's own embedded documentation for `mcp_config.json` states the expected behaviour: once a server is
configured and successfully connected, "discovered tools are automatically added to the agent's toolset and listed
in the system prompt". The inventory we read is that toolset, and it is unchanged.

The host's conversation metadata also names MCP tools as `mcp(<server>/<tool>)` in its permission rules, which is the
shape a loaded server would have produced.

Permission cannot explain the absence: the session ran with `--dangerously-skip-permissions`, so the permission layer
was not gating anything, and the inventory is fixed before permission is consulted.

## Why no separate canary (condition 4)

The canary exists to prove the transport works before a comparison. Here the probe session is the transport test:
it is the same binary, same model, same invocation path as the fourteen comparison sessions already archived, and it
returned a reconciled usage record. A second session to prove the transport would have spent the one authorised
session on something three canaries and fourteen sessions had already established tonight.

The residual risk was named in advance and did not materialise: if the stream had no `init` event the result would
have been INCONCLUSIVE, not FAIL.

## Untested, and what a retest would need

1. **`call_mcp_tool` dispatch.** The host carries a built-in dispatcher taking `serverName`, `toolName` and
   `arguments`, and its changelog says `agy acp` loads client-configured MCP servers lazily through it instead of
   injecting schemas eagerly. If print mode does the same, an unchanged inventory is what lazy loading looks like
   and the server could still be reachable. Settling this needs a session whose prompt invokes `call_mcp_tool` with
   `serverName: hookbrake`, which is a second live session and is not authorised.
2. **An `agy acp` probe.** ACP startup loads MCP servers without a model call, so its log would show a spawn without
   spending quota. That is still a live host process, so it is not authorised either; it is the cheap option if a
   retest is ever wanted.

Neither path changes the classification for the configuration actually tested.

## Rollback

`agy mcp remove hookbrake` alone does not restore the file: it rewrites `mcp_config.json` rather than deleting it.
The probe therefore copies the preserved bytes back and compares hashes.

Verified after the run, independently of the probe's own check:

| File | sha256 now | sha256 before |
| --- | --- | --- |
| `config.json` | `7d2ed9f2…d98ca75` | `7d2ed9f2…d98ca75` |
| `mcp_config.json` | `e3b0c442…b855` (0 B) | `e3b0c442…b855` (0 B) |

`agy mcp list` again reports "No MCP servers configured." The diff set is empty across all four files in
`~/.gemini/config/`.

## Reproducing

    PYTHONPATH=src ~/venv-arm/bin/python tools/probe_stage1.py \
        --host ~/.local/bin/agy --model gemini-4-hydrogen-high --work ~/hb-probe

The script records conditions 1 to 3 and preserves the configuration before it touches anything, registers, runs one
session, reads the inventory from the attempt stream, removes, restores by byte copy, verifies the hashes, classifies
and writes `evidence.json`. It refuses to run at all against a work directory that already holds a probe run.

That refusal is a script-level guard, added after the fact, because the ledger's own rules are not enough: a reconciled
canary advances the cursor to the next entry in the plan, and this plan names two canaries, so a second invocation would
have reserved attempt 2 and spent a second session without complaint. Condition 8 allows exactly one. Tests:
`tests/test_probe_stage1.py`. Verified against the used directory `~/hb-probe`, which it refuses before any host call,
with the host configuration still at the two hashes above.

## Artefacts

`~/hb-probe/`, mode 0700.

| File | sha256 |
| --- | --- |
| `evidence.json` | `ca595fb402ca7f96da947ffb6b7147444fc545a577e93c3d6eeddc7c55cfa261` |
| `evidence-before.json` | `eb6d0b30a02dbb8e99520ebcfc5822544e15bba05ed44fb0cafd4ab8f0cbb0cc` |
| `probe.db` | `50b4882489427069362b369baf23dc38cbd374b2deb8974335762f13a7354300` |
| `probe.db.attempt-1.ndjson` | `2f91f0a438fcedd6a783f436edc784db86b8a78a326f4bb1686cf70edf32e904` |
| `probe-session-host.log` | `9cbbbc5065dbbc2678430e28c3ae620fe56b7ad64998e0ec22099a62a58545b4` |
| `config-before.json` | `87034f29a15ef5f46d8c15fccc0cbc6e9a74039c65a17e28903d580d8089efc6` |

## What this result does not establish

- That Antigravity cannot load MCP servers at all. The inventory result is specific to this configuration and this
  path.
- That HookBrake is adopted, invoked by the model, or saves tokens or money. None of that was measured here.
- That the permission layer would allow a call, or that a permitted call returns a useful answer. No tool call was
  made.
