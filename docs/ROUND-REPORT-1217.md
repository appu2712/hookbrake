# HookBrake — consolidated round report, 17 December 2026

Scope: engineering only, offline. **Nothing was spent today: no provider call, no live registration, no model
invocation.** `~/work/hb-arm` (`directive6/p01`) is untouched at `1a3590d1`; all work is local commits on
`directive6/overnight`, unpushed.

State labels used below: **closed with evidence**, **structurally negative**, **blocked on a supervisor decision**,
**not started**.

---

## 1. Scoped, reversible, authorised MCP registration — partly closed, partly blocked

**Closed with evidence (offline, disposable home, real binary).** `tools/rehearse_agy_mcp.py` drives the installed
official `agy` 1.5.32 through an allowlisted set of subcommands in a throwaway unsigned home: `--version`,
`mcp add/list/remove`, `--settings … mcp list`. Results, three scenarios (no file, zero-byte file, existing unrelated
server):

| Fact established | Result |
| --- | --- |
| Scoped rule `permissions.allow: ["mcp(hookbrake/hookbrake_ask)"]` | accepted by the CLI validator |
| Session-only registration via `mcpServers` in settings | refused by 1.5.32 |
| Unrelated server preserved through add and remove | yes |
| `agy mcp remove` restores the original bytes | **no**, in all three cases |

That last row is the design constraint. Removal cleared our server semantically every time but rewrote the file: absent
and zero-byte configs both came back as a 23-byte empty document, and an existing config was reserialised. The
mechanism is therefore register → capture → run → remove → **independently restore and verify bytes, mode and absence**.
Our restore is an atomic scratch write with the original mode, or an unlink when the file did not exist, followed by a
byte-and-mode comparison that raises on mismatch. Tests: `tests/test_rehearse_agy_mcp.py` (fake CLI for behaviour, real
binary behind `HB_AGY_REAL=1`), `tests/test_legacy_live_entrypoints.py`.

**Stated plainly:** this is a *weaker* form of reversible than a configuration that is never written. It is not
equivalent to the Claude Code route and is not presented as such.

**Closed 23:35 IST with one authorised live session (stage 1).** Supervisor authorised exactly one session under
eleven conditions; the result is in [STAGE1-PROBE.md](STAGE1-PROBE.md). Registration was accepted on the installed
1.6.0 (`agy mcp add` exit 0, server listed enabled with the exact command and env, only `mcp_config.json` changed) and
the session then ran with a 60-tool inventory byte-identical to the frozen baseline, no `hookbrake` name and no
namespaced variant. The host log shows no spawn and no connect attempt. Classified FAIL: non-discovery under the
tested configuration (global `mcp_config.json`, print mode, 1.6.0, pinned model), not universal host incompatibility.
Configuration restored by byte copy and hash-verified; `agy mcp list` again reports none.

The answer to the question this section was blocked on is therefore: registration is safe and reversible in a real
home, and delivery is the open question. One path remains untested and could overturn the FAIL: the host's lazy
`call_mcp_tool` dispatch, prepared as approval A in
[APPROVALS-stage1-followups.md](APPROVALS-stage1-followups.md).

## 2. Native tool surfaces on the other hosts — closed as research, blocked as a decision

The first-party survey, prepared separately (`mcp-host-survey-2026-12-17-c5655f83.txt`), established:

- **Claude Code** has first-class `mcp__<server>__<tool>` tools, non-persistent `--mcp-config` with
  `--strict-mcp-config`, and documented switches out of deferred tool search — but it needs a paid plan, and the free
  routes proxy to a different model, which disqualifies it for an experiment measuring a real host with a pinned model.
- **Codex** exposes individually addressable MCP tools with per-tool allow lists, but the documentation never states
  which model-facing surface a new server lands on. Do not build on it without dumping the real tool array.
- **Cursor** no longer exists as documented; the docs URL now serves Grok Build after the 30 November 2026 rebrand.

Consequence carried into the design: Antigravity carries both the adoption experiment and the token work; Codex is an
optional second adoption host. **Blocked on a supervisor decision** about the host split.

Updated 17 December: the host split assumed Antigravity could deliver the tool to the model. The stage 1 probe shows it
does not do so eagerly ([STAGE1-PROBE.md](STAGE1-PROBE.md)), so the adoption stage is gated on settling delivery, by
approval A or on another host. The split decision is still the supervisor's; what changed is that Antigravity's half of
it now has an unproven precondition.

## 3. Request-owning runtime — closed offline, not launched

**Closed with evidence.** `hookbrake.workflow` composes the user-owned request: typed, operator-approved local work
(semantic repository answer, typed local queries, the two joins below) runs through the batching planner, and the
result enters the request as data with a marker that cannot collide with an existing message. The original message
prefix is preserved verbatim, including completed tool-call pairs, because context-lifecycle dedup needs a
transport-specific proof before it may drop a result. `dispatch` binds that to the durable ledger and refuses to let
pre-computation silently change a voluntary-adoption experiment. Tests: `tests/test_integration_workflow.py`.

**Not started, by design:** the real provider transport. The runtime takes an operator-supplied transport with an
accounting contract; none is bound, and the offline tests use a fake one.

## 4. Genuinely-necessary exploratory round trips — **retracted; the priority stands**

**Retraction, added 17 December 2026 after the supervisor's review of this archive.** This section previously reported a
structural negative and asked whether the priority could be retired. Two claims are withdrawn:

- the universal conclusion that round-trip reduction is impossible on shell-capable hosts;
- the use of the scripted comparator as evidence about autonomous model behaviour.

The comparator was a script written by someone who already knew the answer, so the intermediate facts the task requires a
model to discover were handed to it. Losing to it measures a scripted baseline, not an agent. The measurements below are
**preserved unchanged and relabelled**: they are a scripted-baseline result, nothing more. The three "surviving cases"
are hypotheses, not findings. The priority is not retired and not re-scoped; work continues on tasks needing adaptive
decisions, state changes, implementation, validation and error recovery, with the native agent's full capabilities.

The original text follows, retained as the record of what was claimed and what it measured.

## 4. Genuinely-necessary exploratory round trips — structurally negative

**Structurally negative, with a question back to the supervisor.** Both candidate fixtures were run against a
competent chained native baseline, executed rather than assumed:

| Fixture | Native (chained) | Local | Saving |
| --- | --- | --- | --- |
| wide-trace-cause | 1 call, 343 chars, answered | 1 call, 668 chars | −325 chars, 0 calls |
| lockfile-contradiction | 1 call, 100 chars, answered | 1 call, 254 chars | −154 chars, 0 calls |

The declared obstruction was falsified by measurement: certainty is cheap when the decisive tokens are literal, because
a competent agent searches instead of reading. The structural argument, written up in `docs/MULTISTEP-FINDINGS.md`:
for any question the local engine answers deterministically, a competent agent can write a one-line script and print
exactly what it needs, so the model reads one small result either way.

Three cases survive, and only three: **the agent has no shell** (a mediated surface where calls cannot be chained);
**the data is outside the agent's reach**; or **the computation needs state that outlives one call** (a saving in wall
time, not round trips). Only the first is plausible here, and it is the unverified one.

**Question for the supervisor:** does that retire priority 4 outright, or does he want it re-scoped to the mediated
surface, which cannot be tested without an authorised live session?

## 5. Adoption versus end-to-end kept separate — closed with evidence

`Plan.experiment` (`adoption` | `end-to-end`) is part of the immutable plan, and every launch names it. A launch whose
experiment class differs from the plan's is refused before the transport callback. `workflow.dispatch` refuses to run
pre-computation inside an `adoption` experiment, so a voluntary-use measurement cannot be silently converted into an
assisted one. Tests: `tests/test_overnight_pilot.py`, `tests/test_integration_workflow.py`.

## 6. Remaining acceptance tests and security guarantees — closed with evidence

| Commit | What it guarantees |
| --- | --- |
| `d70430f` | `compact --threshold N` honours N; the digest floor no longer overrides an explicit threshold |
| `4b936d8` | the standalone command runs the same candidate selection as hook and wrapper; identical payload with a stored original |
| `2d81bd8` | invalid UTF-8 is emitted byte for byte with the child's exit code; a secret in an undecodable stream is still redacted, with a notice that says the payload is lossy; emission is deterministic |
| `b5fd02f` | a mandatory notice appears once and outside the payload; the payload ends with its recovery pointer; identical bytes from two fresh sessions |
| `e94e795` | an unrecognised event produces the host's no-op (exit 0, no output, no traceback); an unresolvable handle fails loudly and prints nothing; two payloads never share a handle |
| `fc23255` | no raw secret reaches any file under the state home; a denial stays a denial with no payload; a permitted prefix does not authorise a destructive suffix |

Output redaction with persistent state unavailable was closed earlier in the round (`7897b36`): both streams are scanned
whole in memory, oversize (>1 MiB per stream), non-UTF-8 or unredactable streams are withheld with a note, the exit code
is preserved, and nothing is written to SQLite, an artifact or a temp file. Docs: `docs/STATE-UNAVAILABLE-REDACTION.md`.

**The surface divergence, which was open when the supervisor last read a report, is fixed** (`4b936d8`). Root cause was
one missing pipeline step, not two strategies: the hook and wrapper ran candidate selection after the compactor and the
standalone command did not. One surviving difference is now a **tested product rule**, not a defect: a render may not
replace raw text it cannot hand back, so without `--save-artifacts` the command keeps the raw text and refuses the
diagnostics candidate with the reason recorded.

## 7. Mechanical stop gate — closed with evidence

`hookbrake.pilot` carries the frozen plan, an immutable `Launch` (protocol SHA, exact attempt number, task, arm, kind,
reservation, host, model, build, experiment), a persisted `stopped` singleton, and `Ledger.dispatch`, which reserves
durably, calls the transport exactly once, archives the raw stream privately and reconciles it. A launch is refused
**before the transport is reached** when the protocol revision, experiment class, attempt number, task, arm, kind or
host/model/build differs from the plan, or when a stop is recorded. Every refusal test asserts the transport was never
invoked; that assertion is the difference between a gate and a comment. A transport exception leaves the reservation
pending, which blocks every later attempt. Integrity failure, overrun and a failed canary persist a stop.

The legacy live entry points (`tools/p13_canary.py`, `p13_multistep.py`, `p13_multistep_canary.py`) now refuse before
they can build a command, so no second ungated in-tree path to a provider survives; their dry-run paths and recorded
evidence are untouched.

## 8. Preserve failures — closed

Every failed, void and diagnostic attempt remains in place and none is averaged in. Carried forward from the accepted
interim report: one spent and void Antigravity canary (13,479 tokens), five recorded totals including the frozen canary
(63,149), two probes with unknown usage, the earlier 10,635-token smoke kept separate, and **zero valid comparison
pairs**. Overnight evidence, grades and staged archives were not rewritten or moved.

---

## Measurement, stated without decoration

**The live adoption experiment still has zero valid comparison pairs.** No savings figure is attached to it, because
none was measured. Provider requests remain unknown, not zero.

## Suite evidence

| Run | Collected | Passed | Skipped | Subtests | Reconciliation |
| --- | --- | --- | --- | --- | --- |
| `suite-1217` | 2,139 | 2,136 | 3 | 5,359 | exact node-ID match, 0 duplicates |
| `suite-1217b` | 2,147 | 2,144 | 3 | 5,359 | exact node-ID match, 0 duplicates |
| `suite-1217c` | 2,168 | 2,165 | 3 | 5,359 | exact node-ID match, 0 duplicates |
| `suite-1217d` | 2,304 | 2,301 | 3 | 5,359 | run through `tools/overnight_suite.py`, 10 chunks, resolved package path stamped in every chunk log, 0 failed |
| `suite-1217e` | 2,307 | 2,304 | 3 | 5,359 | same route, after the probe's classification-rule and second-run guard tests landed; 0 failed |

One correction on the record: an early run in this round was contaminated because the virtualenv carries a `.pth` entry
for `~/work/hb-arm/src`, so tests imported the wrong package. Those numbers were discarded, and the harness now binds
its own worktree, proves the resolved package path, stamps it into every chunk log, and has a test that fails loudly if
the imported package is outside the active tree (`5cde9a2`).

That safeguard was bypassed once more on 17 December, by me, at 23:38: four chunks were run as bare `pytest` with my
own file split instead of through the harness, imported `~/work/hb-arm`'s package, and reported green. They measured
nothing and are not in the table. `suite-1217d` is the rerun through the harness, and it is the number that stands.
`tests/conftest.py` now also refuses to start when the imported package sits outside the checkout, so a bare `pytest`
fails loudly rather than quietly testing another tree; the harness remains the route that produces recorded numbers.

## Archive index

- commits `7897b36` … `fc23255` on `directive6/overnight`: `commit.diff`, `commit-diffstat.txt`, `commits.txt`
- suite runs: `suite/` (1217), `suite-b/` (1217b), `suite-c/` (1217c), each with collect/run logs, reconciliation JSON
- obstruction audit before and after the measurement: `obstruction-audit.json`, `obstruction-audit-after.json`
- Antigravity rehearsal log: `agy-mcp-rehearsal.ndjson`
- docs: `docs/MCP-REGISTRATION.md`, `docs/STATE-UNAVAILABLE-REDACTION.md`, `docs/MULTISTEP-FINDINGS.md`
- earlier round reports: `ROUND_REPORT.md`, `ROUND_REPORT_2.md`, this document

## 7. The adaptive comparison — stopped by instruction, and what it showed while it ran

**Status: stopped, six pairs complete, no saving.** The supervisor's third directive stopped the live comparison at
22:51:59, with two sessions killed in flight. This section reports what completed; nothing here is a claim about what
would have happened had it continued.

Six complete pairs over three tasks, all sessions correct on both arms:

| Task | Pairs | Ratios | Median | Range |
| --- | ---: | --- | ---: | --- |
| masked-second-defect | 3 | 0.824, 1.289, 1.436 | 1.289 | 0.824-1.436 |
| measure-then-change | 2 | 0.982, 1.143 | 1.062 | 0.982-1.143 |
| misleading-upstream-log | 1 | 0.864 | 0.864 | single pair, not an estimate |

Pooled over six pairs: median 1.062, range 0.824-1.436, HookBrake smaller in three of six. **On this data HookBrake does
not reduce tokens on adaptive tasks, and on T1 it is worse in two pairs of three.** An earlier pair-1-only reading of
0.883 pooled was reported and did not replicate; it is superseded.

The noise scale was measured by accident: T1 pair 2's native arm ran twice on identical configuration and returned 33,372
and 32,573, a 2.4% spread on a straight repeat. Single-pair differences of that size mean nothing.

**Why it does not save, from the accounting rather than from speculation.** Tokens per turn are stable (median 3,886,
range 3,708-4,874) and the correlation between a session's tokens and its turn count is 0.862. Tool output totals are
small: median 3,165 characters, largest 7,580. Cache reads are 71.7% of the input side. So the differences between arms are
turn-count differences, and there was almost nothing for a compaction mechanism to compact. The interaction analysis
confirms it from the other side: native made 77 tool calls with 8 repeats and 12 failures across seven sessions, hookbrake
67 with 10 repeats and 10 failures across six, and neither arm fell back to a different tool. HookBrake removed no wasted
interactions because it does not see them.

That is the useful sentence: the lever the Rust wait-hint result identified - removing a poll, each worth a cached-context
re-bill - is real, and HookBrake as configured is not pulling it on these tasks.

### The cause, found after the run was stopped

The per-turn trace of the two pairs where the hookbrake arm took three extra turns each found a mechanism rather than
variance, and it was ours.

Every `run_command` output in the hookbrake arm began with: *"A pre-tool hook changed the arguments of this tool call
before it ran. Changed: CommandLine."* HookBrake's autowrap saved the command and substituted a wrapper invocation, and the
host reported that substitution back to the model on every call. A model told that its command was changed checks its
tooling. In T1 pair 3 the hookbrake arm's turns after the fix had already passed the suite were: `which pytest && head -n 5
$(which pytest)`, a re-read of the file it had just edited, a `write_file` of `tests/__init__.py`, and a run of both
spellings of the same command. The native arm did none of those things in either pair.

Counts: the notice appeared on 13 of 13 and 12 of 12 `run_command` outputs in the hookbrake arm and on 0 of 11 and 0 of 9
in the native arm. The alternative explanation was checked and rejected: the bare-`pytest` collection error appears on both
arms, and in pair 3 both hit it exactly once, yet the hookbrake arm still took three more turns.

**The substitution is now removed on this host** (commit `a7d959a`). The guard and the redaction are untouched: neither
rewrites arguments, and both are what the mechanism exists for. The offline proof is a replay of the recorded tool calls
through the current hook: 7 of 7 and 6 of 6 replayed commands carried the notice when recorded, 0 of them produce a rewrite
now, and the guard still denies `rm -rf /` and `curl | sh` while allowing an ordinary test command. What that proves is the
mechanism's behaviour; a turn count needs a model, and the live comparison is stopped.

The consequence for reading the table above: the comparison did not show that compaction cannot work. It showed that our
own hook was charging three turns a session for a wrapper nobody asked for, and that charge is larger than anything the
mechanism was there to save.

**Limitations.** The model is pinned by argument, not observed: the host does not report which model served a session, so
the arms shared a model by construction, not by measurement. Six pairs over three tasks, with T3 at one, cannot estimate an
effect. The host reports tokens per turn and every tool call, but not provider requests, model requests, billing or quota,
so those stay unknown. And the failure heuristic in the interaction analysis reads the first 200 characters of a tool
output for markers; it is good enough to compare arms and is not a precise classifier.
