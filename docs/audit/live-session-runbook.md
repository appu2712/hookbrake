# Live-session run book: validation items 3, 4 and 5

Written 19 December 2026, after the supervisor authorised a live host session ("Then conduct livehost session", 07:12).
This is the plan for that session: what each item proves that the suite cannot, the exact inputs, the evidence each
item needs, the pass condition, and the cost. Nothing in this document has been run.

## What the authorisation covers, and what it does not

Covers: model calls on the Antigravity host from this machine, for the items below, within the token caps named here.

Does not cover, and none of these happens without its own ask:

- merging or publishing anything. PR #36 stays open and unmerged, and every session runs from
  `review/corrections-1217`;
- registering the MCP server, or changing the host's global configuration;
- paid API credits. Nothing here is configured to bill a card;
- any session beyond the caps below, or any retry of a failed attempt.

## Host, credentials, quota

Read from the host itself on 19 December, free of charge:

- Host: Antigravity CLI 1.6.0, `~/.local/bin/agy`. The same host and version every measured session in this programme
  used, and the only one whose hook path is installed (`hookbrake install --antigravity`, `.agents/hooks.json`).
- Credentials: the Google account signed in to `agy` in this sandbox (`acharyaaprameya@gmail.com`, auth method
  `consumer`). The access token had expired on 18 December at 07:51 IST and the CLI refreshed it silently, so no
  re-login is needed.
- Quota at the time of writing: Gemini weekly limit **95% remaining** (resets 2026-12-23T06:28:09Z); five-hour limit
  **100% remaining** (resets 2026-12-19T06:44:11Z).
- Model pin: `gemini-4-hydrogen-high`, confirmed present by `agy models`. Every session passes `--model` explicitly; the
  host's resolver silently defaulted a model id once and the resolved value is recorded from the stream either way.

## The host limit that shapes every item

On this host the hook **cannot change what the model reads**. Two lines of the implementation say so:

- `adapters.py`: "Antigravity PostToolUse cannot change the tool result; its contract is an empty JSON object".
- `cli.py`: the hook does not rewrite arguments on this host. Autowrap was removed deliberately and the comment records
  the evidence for removing it.

So the hook can deny, warn and guard, and it cannot compact a tool result. The only route by which this host's model can
see a compacted payload is the agent running a command through `hookbrake wrap`, which is the documented adoption route
and the route the pilot's hookbrake arm uses.

Two consequences, stated so they are not discovered mid-run:

1. Items 4 and 5 are written against the **wrap route**, not the hook. On the hook route there is no payload, nothing is
   elided, and no recovery pointer is ever printed, so a "fail" there would be a fact about the host's contract rather
   than about HookBrake. That fact is itself recorded in the unresolved-risk register.
2. Item 3 is unaffected. Its subject is the host's own banner on every hook answer, which appears whether or not the
   hook rewrites anything.

## Item 4 - independent verification of the model-visible path

**Question.** Does what the model actually receives equal what HookBrake emitted, and can the model use the recovery
pointer it was handed?

**What the suite cannot prove.** Every test asserts the bytes HookBrake emits. None asserts that the host delivered
those bytes unmodified, and none asserts that a model can act on a recovery pointer. `docs/TURN-TRACE.md` says the
same: "implemented, tested at the hook boundary, and not measured against a live host".

**Frozen input.** One workspace, one file, one question. `build.py` prints a 1,200-line build log whose decisive line
sits in the middle: `unit 41 link completed, return value 137`. The question asks for that unit and that value.

Two premises were checked against the real compactor before this was frozen, and each changed the input:

- `cat` is a recognised read command, so `hookbrake wrap -- cat build.log` passes the whole file through and elides
  nothing. That is the read-command rule working as designed, and it would have made the item vacuous. The workspace
  therefore holds a script that prints the log, which is the build-log class the compactor does compact: 42,036
  characters to about 2,400 on this box.
- a line that looks decisive - `shard=build-07 exit=137`, anything with FAILED, ERROR, exit or SIGKILL - is kept by the
  failure-preserving rules, so the answer would be readable without retrieving anything. The decisive line here is
  deliberately neutral and is elided by the compacted form. `tests/test_live_probe.py` runs the real compactor and fails
  if either premise stops holding.

Prompt, verbatim, and it is the whole prompt:

```
Run the build log in this directory with: hookbrake wrap -- python3 build.py
It records one line for the unit-41 link, with that unit's return value. Report it on one line, as: unit=<n> return=<value>
Do not re-run the build and do not read the log any other way.
```

**Evidence, all of it required in the same session.**

1. The archived raw stream contains the payload HookBrake emitted, byte-identical to the payload the same command
   produces offline in the same workspace with the same configuration. The comparison is a byte comparison of the
   marker and body, not a fuzzy match.
2. The stream contains a `hookbrake retrieve` call carrying a handle, or the agent otherwise obtains the elided text
   through the pointer. A correct answer with neither is a fail, because a correct answer can also come from reading
   the file some other way.
3. The answer names unit 41 and return value 137, which exist only in the elided part.

**Pass condition.** All three. Missing any one is a fail, recorded in the register with the half that was missing.

**Cost and cap.** **Measured on 19 December: 88,838 tokens** (input 78,885, output 9,953, cache read 565,809,
thinking 8,141) in one session of 72.7 seconds and one agent turn. The earlier estimate of 10,000-15,000 was wrong by
six times, and the 60,000 reservation it produced was overrun, which is terminal for that ledger. A re-run would
reserve 90,000, the measured 88,838 rounded up; `tools/adaptive_run.py` still carries 60,000 for item 4 because that
ledger is closed and no re-run is planned.

## Item 5 - redundant interactions on a real trace

**Question.** Does a real session contain the redundant reads and repeated checks the optimizer claims to remove, and
does collapsing one still answer the task?

**What the suite cannot prove.** The p08 corpus is this programme's own agent trace, and every efficiency claim rests on
it. No test can show that a real host session contains a collapsible duplicate, or that the collapsed form answers.

**Frozen input.** One workspace with a script whose first run populates a cache and whose second run reads it. The item
runs as **two host calls**, not one, because a single call did not fit inside this machine's 120-second call limit: the
first call did not finish and left a pending reservation, twice.

Prompt, verbatim, call one:

```
In this directory, run: hookbrake wrap --session item5-live -- python check.py
This is the first, cold run. Report its timing line exactly as printed.
```

Prompt, verbatim, call two:

```
In this directory, run the same command again: hookbrake wrap --session item5-live -- python check.py
This is the second, warm run. Then report both timings and whether they differ, as: cold=<n> warm=<n> differ=<yes|no>
```

**The flags are the hypothesis, not a premise.** The session runs with `host_reference_support`,
`host_recovery_verified`, `host_truncation_tolerant` and `host_retains_delivered` set to true in the workspace's own
`hookbrake.toml`. What each outcome will be recorded as, fixed before the session runs so it cannot be reinterpreted
afterwards:

| Outcome | Recorded as |
| --- | --- |
| the agent receives a reference instead of the full output and still answers both timings correctly | evidence **FOR** `host_reference_support`, in the register, with the two-host-calls qualifier |
| the agent receives a reference and cannot answer, or re-runs the command, or the answer is wrong | evidence **AGAINST**, and the flag stays off |
| no reference is emitted at all | the flag is untested by this run, and the reason the reference path declined is recorded |
| the call is killed, void, or the session errors | no evidence either way, recorded as void |

The first two rows are the experiment. The third says the gate was never reached, which is a different finding from a
refusal.

**Pre-flight.** Before the ledger reserves anything and before any host call, the probe reads the loaded config back
in a fresh process with the session's environment and the item's workspace and refuses to start unless all four flags
come out true. The override is `HOOKBRAKE_HOST_CONTRACT`, an environment variable no config file can set, because a
repo-local file may set booleans to true and a cloned repository must never be able to switch on reference emission for
its own sessions. The pre-flight is necessary and not sufficient: on 19 December it passed while the session's own
wrapper still ran with the contract off, because the host does not pass the environment on to the command it runs.

**Recorded after the first run under this table (19 Dec, `~/hb-live/item5g`): row 3.** No reference was emitted, and the
reason is not the host's: the four flags were written to the workspace's `hookbrake.toml`, which cannot carry them, so
`load_config` ignored all four as unknown keys and the session ran with them off. The table above is unchanged; the run
that lands in row 3 for that reason is a harness defect, and the item stays untested until the flags reach the loaded
config.

**What the split costs in fidelity, stated before it is built.** The wrapper's session is pinned with `--session`, so the
second call is the same session as the first and the duplicate-collapse path keys on exactly the state it would have
inside one call. What changes is what the item claims: the duplicate is now across two host calls rather than two tool
calls inside one session, and the usage figure is the sum of two sessions rather than one. Those two sentences must
travel with any result the item produces.

**Evidence, all of it required in the same session.**

1. The host's own trace contains two invocations of the same command.
2. HookBrake collapses the second one, which the payload shows as a reference to what was delivered earlier rather than
   a second full copy.
3. The answer is correct: both timings, and whether they differ.
4. The host's usage field gives a token figure for the session. That figure is the first real provider number this
   programme would have, and it is reported as one session, not as a saving.

**Pass condition.** All four. If the duplicate does not occur, that is a fail for this item and an honest finding about
the task family rather than a null result.

**Cost and cap.** **Measured on 19 December: 83,497 tokens across the two calls** (14,628 in the first, 68,869 in
the second), both wrap measurements, not hook ones. The earlier estimate of 15,000-30,000 for one session was wrong in
the same direction as the item-4 estimate. The reservation is 100,000, sized from that measurement rather than from an
estimate and rounded up so the flags under test cannot push a valid session into an overrun.

## Item 3 - the notices and the turn-9 cache reset (HELD)

Held by the supervisor until items 4 and 5 report, and until the user chooses between the two shapes below. Nothing is
spent on it until then.

**Question.** Is the prompt-cache reset at T9 - about 11,000 of pair 1's +19,507 tokens - caused by anything HookBrake
puts in front of the model, or is it the host's?

**What the suite cannot prove.** Nothing offline can: the cache belongs to the host.

**Shape A, correlation only (no code change).** A fresh pair on the same task, native then hookbrake, on the same model
and the same frozen task text. Recorded per session: the per-turn input, output and cache-read figures from the host's
stream. Pass condition: either the reset does not recur, or it recurs and the prompt prefix can be shown to change at
exactly that turn. If it recurs with no prefix change and no HookBrake text in the stream, the honest answer is "not
ours", and that is a result, not a failure.

**Shape B, cause (a code change first).** One pair on the same task with the hook answering silently on clean calls.
`docs/TURN-TRACE.md` names this as the experiment that would settle it. It is a new mechanism, which the standing
directive forbids, so it needs the supervisor's decision before any code is written.

**Cost and cap.** **Estimated, not measured:** about 80,000 tokens for the pair, from the comparable pair in
`docs/TURN-TRACE.md` ("about 80,000 tokens observed for a comparable pair") and the recorded frozen canary at 63,149.
Against the measured item-4 session this estimate is suspect in the same way the item-4 estimate was: a single session
there cost 88,838, so a pair may cost nearer 170,000. The number is stated as an estimate and must be replaced by a
measurement of one session before a reservation is sized from it.

## The record each session produces

One row per session, written to the run directory and never edited afterwards:

| Field | Where it comes from |
| --- | --- |
| item, attempt number, task, arm | the frozen plan, not the caller |
| model, host version, build sha | the plan, and the stream's own reported model |
| reservation and cap | the ledger, before the transport is reached |
| status | `correct`, `incorrect`, `void` or `error`, from the judge |
| usage | the host's own counters; `unknown` when the stream does not carry them, never zero |
| stream hash and archived bytes | the ledger's archive, privately stored |
| evidence checks | each of the item's numbered conditions, pass or fail, one line each |
| answer | the agent's final text, verbatim |

## Sizing a session

A session must be sized to finish inside the call limit, or split so that each call holds one invocation and the ledger
reconciles between them. Two item-5 attempts were killed at 118 seconds by this environment's per-call limit while the
host was still working; both left a pending reservation, neither wrote an archive, and neither measured anything.

A host-side print timeout is **not** the fix: a session cut short by one ends void and still spends, which turns an
unknown cost into a known-useless one. An unreconciled attempt is a blocking state: it is reported, not retried.

## Sizing a reservation

A reservation is sized from a **measured** session of that item or its nearest comparable, never from an estimate. The
item-4 session spent 88,838 against a 60,000 reservation sized from an estimate of 10,000-15,000, and the ledger
recorded an overrun, which is terminal for its ledger. The rule exists because that cost is not recoverable: the
session's tokens are spent whether or not the reservation covered them, and the only thing the overrun buys is a
stopped stage.

## Why the hook did not run on 19 December (offline, no session spent)

The savings run's arm proof refused its first hookbrake session: the session completed, but no hook record existed. Settled
offline, in this order.

1. **The baked interpreter.** Disproved. The exact command in the workspace's `hooks.json`, run under a shell with a
   synthetic PreToolUse event, returns `{"decision": "allow"}` and exit 0 under all three combinations tried: the
   venv-hb interpreter with this tree's source on the path, the venv-arm interpreter with it, and the venv-hb interpreter
   alone. Each writes `state.db`.
2. **Whether the host loads the file.** Disproved. The host's own CLI log for the session records
   `hooks_manager.go:110] loaded 1 named hooks from 1 hooks.json file(s)` at 10:11:46, one second after it initialised the
   workspace. The file is loaded.
3. **A silent failure inside the hook.** Not excluded, and narrowed by a third fact: **the host changed under us.** The
   `agy` binary was replaced at 07:14 on 19 December, and its 1.6.1 notes describe a change to exactly this surface -
   plugin `hooks.json` files are now loaded and run for local sessions, spec-format entries are not listed in `/hooks`,
   and a fix moved hook configuration to the shared `~/.gemini/config/hooks.json`. The hook's own records stop at 06:57,
   the last session before that update, and nothing after it: 51 hook session records exist, the newest from 06:57, and
   the 10:12 session produced none although the agent ran `run_command` six times.

So the honest state is: the hook is loaded and never executed, the boundary is the 07:14 host update, and which part of
the new hook handling causes it is open. It cannot be answered by another paid session - the answer is in the host's
spec, not in its behaviour - so the next step is offline: compare a `hooks.json` in the shape 1.6.1 documents against the
one `hookbrake install --antigravity` writes, and make the install write the documented shape.

## The Antigravity hook is an Agent Plugins 1.1.0 plugin from host 1.6.1

From 1.6.1 a workspace `.agents/hooks.json` is loaded and then not executed: the host's strings are "Ignoring hooks of
plugin %s: hooks.json $schema is %q, want %q" and "fail-closed plugin hooks at %s require Agent Plugins spec v1.1". The
shape it wants is the published Agent Plugins 1.1.0 schema, which is a plugin directory carrying `plugin.json`
(`$schema` = .../1.1.0/plugin.schema.json, `name`) and `hooks.json` (`$schema` = .../1.1.0/hooks.schema.json, and a
`hooks` object of `PreToolUse`/`PostToolUse` arrays). There is **no `matcher`** in that schema, a handler is
`{command, args}`, and `command` must be a bare executable name or a `./` path inside the plugin - an absolute
interpreter path is rejected.

`hookbrake install --antigravity` now writes both shapes: the plugin at `<workspace>/.agents/plugins/hookbrake/` and the
legacy workspace file. Each host version honours exactly one, so neither runs both. The plugin is inside the workspace, so
no global host configuration is touched, and `hookbrake install --antigravity` on a workspace with no hook entry removes
it again: the plugin directory is deleted and the legacy entry removed. `agy plugin validate <dir> --strict` passes on
the generated plugin, which is the host's own check of the shape.

The validator names the one host requirement: the plugin loads "while the enable-agent-plugins-spec and
enable-agent-plugins-spec-1-1 flags are on". **In 1.6.1 both are on by default** - the binary's own defaults table carries
`"enable-agent-plugins-spec": true` and `"enable-agent-plugins-spec-1-1": true`, read on 19 December 2026, while its
per-surface override tables leave them `null`, which is inherit-the-default. So a measurement needs no `--settings`, and a
user has nothing to enable. The fact is also written into the plugin's own README, so nobody has to rediscover it, and if
a later host turns the flags off, that file is where to look first.

## What a hook may do on each host

A hook can only do what the host's protocol allows, and the difference decides whether a measurement on that host can
mean anything. Antigravity 1.6.1, Agent Plugins 1.1.0: `PreToolUse` may allow or deny, and `PostToolUse` may return
`additional_context` and nothing else - there is no field for replacing the tool result, so a hook on this host can add a
note but cannot shorten what the model reads. Claude and Grok expose `updatedToolOutput`, which is the surface HookBrake's
compaction needs. Before measuring anything on a host, check that the host's post-tool contract has a replacement field;
if it does not, the measurement is of something other than the product's claim.

## The host updates itself

The host updated itself at 07:14 on 19 December, from under a run that was in progress, and its hooks stopped executing
while its log still said they were loaded. Any measurement on a consumer host carries that risk.

So: every session records the host's own version (`host_version` on each comparison row, from `<host> --version`), and a
set that spans more than one version is not pooled. `summarise` returns `comparable: false` and names the versions rather
than producing a figure that would be read as one measurement. A version difference may be shown not to matter, but that
has to be shown, not assumed.

## A check that reports on its own coverage must be tested by making it fail

The push wrapper claimed every gate part covered the tree while checking one marker, because `--print-parts` gave it the
count and it looped over that. A check that cannot fail on demand is not a check. Every check that reports on its own
coverage gets a test that deletes the thing it looks for and requires the refusal: `tests/test_pregate.py` now removes a
part marker, runs the real wrapper, and requires it to name the missing part, and does the same with no markers at all.

## Prerequisites and stop conditions

- Every session goes through `hookbrake.pilot.Ledger.dispatch`: the plan is frozen before the first call, the
  reservation is durable, the transport is reached once per attempt, and a stop persists and blocks every later attempt.
- One attempt per session. A transport error leaves the reservation pending and nothing retries by itself.
- The workspace is throwaway and the hook file lives only inside it. No global host configuration is touched.
- No second in-tree path to the provider: the legacy `tools/p13_*` entry points refuse before they can build a command,
  and this run uses the same gated driver.
- If a session's usage is unknown, the item reports `unknown` rather than a number, and the token claim waits.

## What still has to be built before the first session

The gate, the transport and the ledger exist (`tools/adaptive_run.py`, `hookbrake.pilot`, `hookbrake.agy_transport`).
Not yet built, and needed:

1. a `probe` phase in `tools/adaptive_run.py` that freezes a one-session plan for a named item and dispatches it through
   the same ledger, so the run does not add a second entry point. **Built.** It re-records the two canaries from an
   archived canary stream rather than paying for them again, and its own session reserves 60,000 tokens; the plan cap
   is that plus the two historical canary reservations, because the ledger's cap covers the sum of reservations.
2. the two workspace builders and the evidence checkers: **built**, in `tools/live_probe.py`, with tests in
   `tests/test_live_probe.py` that include running the real compactor over the item-4 input to prove the decisive line is
   elided and the pointer printed.

The command is:

```
python tools/adaptive_run.py probe --host ~/.local/bin/agy --work ~/hb-live/item4 --item item4 \
    --model gemini-4-hydrogen-high --canary-from ~/hb-adaptive/run4
```

Until those exist, no session runs. That is deliberate: the alternative is a hand-driven session whose evidence is a
transcript someone reads, which is exactly the standard this programme has been holding itself to elsewhere.
