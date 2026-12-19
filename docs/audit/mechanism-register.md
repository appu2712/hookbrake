# Mechanism register

One entry per optimisation mechanism, with the seven fields the supervisor asked for. This is the deliverable: not an
architecture document, a register a reader can check. Every field is grounded in a code path, a test, or a measurement
that exists; where a number has not been measured, the field says **unmeasured** rather than estimating.

No mechanism here has a measured saving on real work. Every benefit figure in this register is characters on synthetic
fixtures, and the only two live sessions we have (the turn-count pairs) show the hookbrake arm above native. That
statement belongs at the top of the register, not at the bottom.

Legend for **measurable benefit**: `chars-only` means the figure comes from fixture payloads and is characters, not
tokens, on generated files. `unmeasured` means no number exists.

---

## 1. Command-output compaction (`compact_output`, hold mode)

- **Supported integration surface.** Any shell command run through `hookbrake wrap -- <cmd>`; also the pre-tool hook
  path for hosts whose hooks can replace a tool result (`hookbrake hook --harness <host>`).
- **Actual invocation path.** `cli.py wrap` → `wrapper.run_wrapped_command` → `compactor.compact_output` →
  `_write_artifact` (store) + render → emitted through `execution.emit_exact`.
- **Adoption requirements.** Install the wrapper around the commands the model runs, or install the host hook. Needs a
  writable artifact store (`HOOKBRAKE_HOME` or the state directory); no provider access; no extra model call.
- **Correctness guarantees.** The original is stored byte-exactly and reachable by handle (`_write_artifact`, hard-link,
  0600); the payload names the route (`hookbrake retrieve <handle>`); a payload that drops a fact the loss definition
  can see is refused (`coverage.extraction_coverage`); a rejection emits the original byte for byte
  (`tests/test_b1_candidates.py`, `test_stream_invariants.py`); pass-through adds zero bytes
  (`tools/passthrough_baseline.py`, 31 fixtures x 2 configurations).
- **Total overhead.** Characters: the pointer line, ~90-140 characters depending on mode. Calls: none added. Ledger:
  one local decision row per call. Measured: pass-through delta 0 on every fixture.
- **Measurable benefit.** chars-only, and contested. On the four cohort families the event render was refused or the
  compactor declined; where a payload was chosen, the net after one retrieval was positive on some files and negative on
  others (`docs/audit/index-net-costing.md`). On real sessions, unmeasured.
- **Abandonment criteria.** Remove the mechanism if, in a live comparison with its own scoped authorisation, the arm
  with compaction is not better on total task consumption across at least 9 pairs, or if any payload is found to drop a
  fact the oracle can see. Either condition is sufficient; neither is a tuning signal.

## 2. Stream mode with cutoff (`HOOKBRAKE_WRAP_MODE=stream`)

- **Supported integration surface.** Long-running commands whose output would otherwise flood the context.
- **Actual invocation path.** `wrapper.run_wrapped_command` with mode `stream` → incremental read → cutoff marker →
  digest of the held remainder.
- **Adoption requirements.** Opt-in by environment variable; nothing else changes.
- **Correctness guarantees.** Byte-identical below the cutoff (`test_stream_under_cutoff_stays_byte_identical`); the
  full output is still stored and retrievable; the marker states the cutoff and the digest follows at the end.
- **Total overhead.** The marker text, ~200 characters, once per crossing. Calls: none.
- **Measurable benefit.** chars-only: on the 46,472-byte fixture the held remainder is the saving; the exact figure is
  in `tests/test_stream_invariants.py`. Real-work effect unmeasured.
- **Abandonment criteria.** Abandon if the marker or the partial emission ever changes the bytes of a payload under the
  cutoff, or if a live comparison shows no improvement in total consumption.

## 3. Diagnostics event render (`diagnostics-events`)

- **Supported integration surface.** Test-runner and compiler output: pytest, jest, tsc, go test, rustc, clang, gcc,
  MSBuild/Roslyn, and the generic `path:line: message` form.
- **Actual invocation path.** `controller._build("diagnostics-events")` → `diagnostics.candidates` →
  `diagnostics.render` → `invariants.verify("diagnostic-facts")` → chosen only if it clears the standard.
- **Adoption requirements.** None beyond the wrapper or hook; the parser registry picks the format.
- **Correctness guarantees.** Every value, place, build diagnostic and diff hunk the original carried is shown, counted
  or routable (`coverage.extraction_coverage`); identities are qualified from each side's own text; the renderer's own
  claims are checked against a re-parse.
- **Total overhead.** Zero added calls; the payload is smaller than the original by construction or it is not offered.
- **Measurable benefit.** chars-only, and negative in the net: on cohort 8 this render was refused on three of four
  files for dropping facts; where it was offered and chosen (cohorts 6, 7) the verifier of the time was blind to the
  shapes it dropped. Net after retrieval was never positive for it on these fixtures.
- **Abandonment criteria.** Abandon if, after the loss definition has been stable for two consecutive cohorts, the
  render is refused on more than half the files it is built for. That is a refusal-rate criterion, not a size one.

## 4. Diagnostics index (`diagnostics-indexed`) and artifact retrieval

- **Supported integration surface.** The same diagnostic payloads, where the model's question can be answered from an
  index plus one bounded retrieval.
- **Actual invocation path.** `controller._build("diagnostics-indexed")` → `_write_artifact` → `artifacts.index_artifact`
  → payload names `hookbrake retrieve <handle> --event <id>`; `_verify` **uses** that route and refuses an index whose
  only reader returns the whole original.
- **Adoption requirements.** A writable artifact store and an indexed artifact. The model must be willing to make a
  retrieval call; nothing forces it.
- **Correctness guarantees.** The stored original is verified against the payload's source before admission; the route
  is checked by using it and comparing its size with the original; `facts_verified` stays `None` because nothing is
  compared fact by fact, so the candidate is never reported as if it had been.
- **Total overhead.** One retrieval call per question that needs detail. That call is the whole cost and it is not
  free: the net is positive only when the question is narrow enough for one event to answer it.
- **Measurable benefit.** chars-only, net: cohort 10 showed +1,518, +484 and +1,123 characters net for one retrieval,
  and negative (-317, -394, -298) if the whole original is read. Two retrievals leave +156 and +920; four leave -427 and
  +485. Real-work effect unmeasured, and the assumption that a model reading an index answers as well as one reading
  the render has never been tested (`unresolved-risk-register.md`, specified experiment, 24 sessions).
- **Abandonment criteria.** Abandon the branch outright, not tune it, if in that experiment the index arm misses the
  assertion values or the failure message in 2 of 12 runs, averages more than one retrieval per run, or is wrong about
  identity or location in any run.

## 5. Shape compaction (`compact_shapes`: JSON, tables)

- **Supported integration surface.** JSON documents and table-shaped output.
- **Actual invocation path.** `compactor` with the `shapes` switch, chosen by the same controller path as (1).
- **Adoption requirements.** The switch, off by default.
- **Correctness guarantees.** JSON is whitespace-only (lossless); table row elision is disabled, which is containment
  rather than a solution (`unresolved-risk-register.md`, C15).
- **Total overhead.** None added; a shape that cannot be compacted losslessly is not offered.
- **Measurable benefit.** chars-only, and small: JSON whitespace removal rarely earns its place (C15). Unmeasured on
  real work.
- **Abandonment criteria.** Abandon if a shape ever needs a lossy transform to earn its place; the register already
  records that any future structured-data optimiser must preserve exact literals, order and escapes.

## 6. Controller (strategy selection under a safety standard)

- **Supported integration surface.** All of the above; it is the chooser, not a mechanism itself.
- **Actual invocation path.** `controller.decide` → per-strategy `_build` → `_verify` → post-gates → gain floor →
  `apply_safety_standard` → `Choice`. Reasons are recorded for every rejection.
- **Adoption requirements.** `controller_enabled` is **false** by default; it is off unless configured on.
- **Correctness guarantees.** Never raises: an internal fault becomes a recorded decline with the original emitted.
  Three distinct decline reasons (nothing built, every candidate refused, verified but too small). The oracle
  (`invariants`) is called by the controller, not owned by it; see the note below.
- **Total overhead.** Zero characters when it declines; a decision row when it chooses.
- **Measurable benefit.** None demonstrated. Cohorts 6 to 10 are the evidence, and they are declines or net-negative
  choices on every file measured.
- **Abandonment criteria.** If a live comparison with its own authorisation shows the controller's choices are not
  better than native on total task consumption, remove the controller and keep the mechanisms available individually.

## 7. MCP tool surface (`hookbrake mcp`, reached by `call_mcp_tool`)

- **Supported integration surface.** Hosts with MCP dispatch: proven on Antigravity through the lazy `call_mcp_tool`
  path (approval A2, 5 steps, 15,719 tokens, PASS).
- **Actual invocation path.** Host → MCP server → `mcp_server.py` tools (`check_command`, `retrieve`, …).
- **Adoption requirements.** Registration in the host's MCP configuration; the host must dispatch lazily or eagerly.
  Eager injection was not observed to work (stage 1 and approval A FAILs, both scoped to that path).
- **Correctness guarantees.** The server exposes only the documented tools; the destructive-command verdict returned to
  the model in A2 was HookBrake's own; no credentials in the tool surface (checked in `conditions.3_exposure`).
- **Total overhead.** Tool descriptors in the host's context; the schema text is the cost and it is charged whether the
  model uses the tool or not.
- **Measurable benefit.** unmeasured. Delivery is proven; adoption, invocation by choice and any saving are not.
- **Abandonment criteria.** Abandon the MCP surface for a host if a live session shows the model does not invoke the
  tools when they would apply, in 2 consecutive scoped experiments on that host.

## 8. Local answer engine (`hookbrake ask`, repotools)

- **Supported integration surface.** Repository questions that can be answered from a local index instead of a tool
  round trip.
- **Actual invocation path.** `cli.py ask` → `localquery`/`repotools` → index over the workspace.
- **Adoption requirements.** A built index; the model or the user must ask the question through it.
- **Correctness guarantees.** An answer is labelled with what it looked at and how many files it examined; an
  unsupported question is `UNKNOWN`, never a guess.
- **Total overhead.** Index build and refresh, local only; one call avoided when it answers.
- **Measurable benefit.** unmeasured. The mechanism's purpose is to remove a model interaction, so its benefit is in
  calls, not characters, and no live measurement exists.
- **Abandonment criteria.** Abandon if a scoped live comparison shows the model's total consumption is not lower when
  the engine is available, or if any answer is wrong in a way the labels did not disclose.

---

## The oracle's independence, stated honestly

The supervisor asked whether the generator can influence its own check. Today's merge unified **two oracles**; it did
not put the oracle inside the generator. Concretely:

- `coverage.extraction_coverage` reads the original's own text with grammar-agnostic detectors and never consults the
  parser or the renderer. `invariants.diagnostic_invariants` calls it before parsing either side.
- The candidate path (`candidate.py`) calls `invariants.verify`, so the same oracle judges the generator's output.
- **What is not independent:** `diagnostics.render` and the parsers are the generator, and the renderer's own
  `facts_preserved` is a *second* reading that the tests use. It is not the oracle the controller consults, but it lives
  in the generator's module and reads the generator's output. A defect that made both the renderer and its fact reader
  wrong in the same direction would be invisible to it. That is why the loss definition reads text, not parsed events.
- **Named defect to fix:** `diagnostics._index_entries` decides whether a payload is an index and routes verification to
  `index_verifiable`, which is code in the generator's module choosing which check applies to its own output. The check
  itself is independent; the *choice* is not. It should move into `invariants`.

## The pre-push gate

Not an optimisation mechanism; recorded here because every number in this register is only as good as the tree it was
measured on, and the gate is what keeps that tree compiling.

- **What it runs:** `tools/pregate.py` compiles every Python file under `src/`, `tests/` and `tools/` with `py_compile`,
  then runs the whole suite with the `timing` tests deselected, and exits non-zero if either fails. `tools/push.sh` runs
  it and refuses the push on failure.
- **Why it is a wrapper and not a git hook:** every git command in this environment runs with
  `-c core.hooksPath=/dev/null`, so a committed hook never fires. The hook stays in `.githooks/` for a normal clone; the
  wrapper is the control that survives here.
- **The honest limit, for whoever runs this on a one-CPU box:** the suite needs about 200 seconds of CPU and a single
  shell call is killed at 120 seconds, so the whole gate cannot complete in one call. It is run as two halves, each of
  which writes a marker keyed to `git rev-parse HEAD` plus the dirty flag; the wrapper refuses to push unless both
  markers match the exact tree. A stale half, a missing half, or a half run on different code cannot pass for a gate.
  On a machine with more than one CPU the gate runs whole and the markers are not needed.
- **What the gate has caught:** a 57-site mechanical edit that broke three test files with a SyntaxError (the reason the
  gate exists), and two wall-clock tests that fail only under load (`test_compactor_failure_ids::TestHugeLines::
  test_clipping_is_linear`, `test_new_features::SecretScanTests::test_huge_input_bounded`), both now marked `timing`
  with their reasons and still run in the default suite.

## Caught in time: the arm-flag leak

`harness.apply_arm_flags` set `diagnostics.TEMPLATES_ENABLED` and never put it back, so anything that ran after an arm in
the same process rendered through the summary renderer. It was found by the pre-push gate, which runs the whole suite in
one process, and it failed a chained-cause test that passes in isolation.

Nothing measured was affected, and that is pinned by tests rather than argued:

- The pass-through baseline cannot depend on the flag. The same fixture measured with `TEMPLATES_ENABLED` forced True and
  forced False gives identical numbers, because the baseline runs with nothing active and no candidate is ever rendered.
- No arm could inherit a previous arm's value. `settings_for_arm` decides the flag for every wrapped arm - True when the
  arm declares templates, False when it does not - so each arm sets it before its own run. The unwrapped arm sets no
  module flag and runs with compaction and redaction off, so the renderer is not in its path.
- `templates` is the only feature whose switch is module state; every other switch is a wrapper setting passed per call,
  always on, or unwired at this commit. So there was one leak, not a family of them.
- The other two module-level caches in the tree, `wrapper._STREAM_SWITCH_CACHE` and `config._TOMLI_BROKEN`, are keyed by
  what they cache and are not in a rendering path. They are named in `tests/test_measurement_isolation.py` so a future
  one has to be considered rather than discovered.

The fix: `run_arm` restores the flags it set, in a `finally`, and a test pins both the restore and the three answers
above.

## The lesson the Windows work keeps teaching

A shared representation - a path form, a flag set - gets assumed rather than swept. Two fixes today were correct and
incomplete for exactly that reason: `os.O_NOFOLLOW` was fixed and `os.O_NONBLOCK` was left beside it, and the repo index
was taught POSIX paths while `deps` and `repotools` kept comparing native ones. Both were found by a CI cycle rather than
by the change that caused them.

The rule that follows: **a fix to a representation is followed by a sweep of its consumers in the same change.** Two
static tests exist so the sweep does not depend on remembering it - `tests/test_no_posix_only_attributes.py` for
POSIX-only os attributes and imports, and `tests/test_path_representation.py` for relative paths that are stringified
instead of `.as_posix()`. Both fail on a new instance rather than waiting for a runner to find it.

## Deliberate behaviour change: the raw log is saved where hard links are unavailable

`compactor._write_artifact` writes the payload to a temporary name and hard-links it to a content-derived final name, so
the final name never holds a partial file and an existing name is never overwritten. Where `os.link` is refused - a
privilege or a filesystem Windows may not provide - the function returned `None`, and every compaction on that host said
"full output could not be saved". The recovery pointer pointed at nothing and the raw log was gone.

**What changed:** a refused link now falls back to `os.rename`, guarded by an existence check. Both documented properties
survive: the bytes are complete in the temporary file before the final name appears, and an existing name is not
overwritten (checked first, and refused by `rename` itself on Windows).

**The assertion that was replaced, and why it was wrong:**
`tests/test_artifact_writer.py::TestArtifactWriter::test_hardlink_unsupported_fails_safe` asserted that a refused link
leaves no file, raises nothing, and leaves no orphan. Its comment called that "fail safe". It is the opposite: the state
it protects is the user's log being discarded, which is exactly the failure the recovery pointer exists to prevent. The
test now asserts the log is saved and no orphan temporary file remains. This is a behaviour change recorded deliberately,
not a test bent to fit the code: the design's own properties are unchanged.

## The reuse read of an artifact is binary, so a repeated save is not refused

`compactor._write_artifact` names the file after the content hash. When that name already exists it reads the existing
file back and reuses it only if the bytes are identical; anything else is left untouched and the write fails safe. The
read used `os.O_RDONLY` without `os.O_BINARY`, and on Windows a text-mode descriptor translates CRLF to LF, so the
comparison saw different content for any log that carried the platform's own line endings. The second save of the same
output was therefore refused, and the raw log was lost on exactly the runs that repeat - the case a harness needs it for.

**What changed:** the reuse read opens with `O_BINARY` where the platform defines it. Nothing about the reuse rule moved:
identical bytes are reused, different bytes are never overwritten.

**Why the existing test did not catch it:** `test_identical_content_is_reused_not_rewritten` reuses `"same\n"`, which has
no CRLF to translate, so a text-mode read returns it unchanged and the test passes on every platform.
`test_identical_content_with_crlf_is_reused_too` now reuses CRLF content, which is the shape a Windows log actually has.

**How it was found, and why that matters:** not by a test and not by reading the code in the abstract. The Windows legs
said "full output could not be saved" for two tests that run the wrapper twice, and the marker alone cannot say which of
the writer's four failure returns fired. The writer now prints its reason to stderr when `HOOKBRAKE_ARTIFACT_DEBUG` is
set, which the suite sets. One leg later the branch was named. A failure marker that says only "could not be saved" is a
guess waiting to be made; a reason is one CI cycle.

## Output compaction is unreachable through the Antigravity hook

1. **Supported integration surface.** Antigravity CLI 1.6.0, through the project hook file `hookbrake install
   --antigravity` writes (`.agents/hooks.json`). This is the host every live session in this programme has run on.
2. **Actual invocation path.** The pre-tool hook can deny, warn and guard. It cannot change what the model reads: the
   host's PostToolUse contract is an empty JSON object, and `adapters.py` says so in one line ("Antigravity PostToolUse
   cannot change the tool result; its contract is an empty JSON object"). Argument rewriting, which was the route by
   which a command reached `hookbrake wrap`, was removed deliberately (`cli.py`, with the evidence in
   `docs/TURN-TRACE.md`). So on this host there is no path from the hook to a compacted tool result.
3. **Adoption requirements.** The only route is the agent running the command through `hookbrake wrap` itself, which is
   a choice the agent makes, not something the hook can impose. That makes compaction on this host an adoption question,
   not an interception question.
4. **Correctness guarantees.** Unchanged for everything the hook does do: the guard denies, warnings are emitted, and
   nothing the hook sends alters the model's view. What is lost is the claim that this host's hook compacts output -
   it does not, and it cannot.
5. **Total overhead.** The hook's own work only: a decision per tool call. No compaction, so no saving and no cost from
   compaction.
6. **Measurable benefit.** **None measured, and none measurable through the hook on this host.** The check that
   established this is in the next section and is the reason this entry exists: every archived live session in the
   programme contains zero compaction markers, so no efficiency figure the programme holds is a live measurement of
   hook compaction.
7. **Explicit abandonment criteria.** If a future host version lets a post-tool hook replace the result, this entry is
   re-measured before any claim is made. Until then, no saving may be attributed to the hook on this host, and any
   document that does is corrected rather than qualified.

This is a limit of the host's hook contract, not a defect introduced here. The hook does what the contract allows, and
the contract does not include the result.

## No live session in this programme has compacted anything

Checked 19 December over every archived live stream the programme holds - 34 ndjson files under `~/hb-adaptive`
(`run`, `run2`, `run3`, `run4` and the canaries) and the three probe directories:

- `[hookbrake` appears in exactly one file, `hb-probe-a2/probe.db.attempt-1.ndjson`, three times, and all three are the
  destructive-rm guard denying a command. That is the guard, not compaction.
- `compacted`, `raw log` and `hookbrake wrap`: zero occurrences in every one of the 34.
- The hookbrake arms of `run3` and `run4` contain the host's notice ("A pre-tool hook changed the arguments of this tool
  call before it ran") 7, 6, 5 and 5, 4 times; the native arms contain nothing.

What that means for the numbers, stated plainly because a misattributed saving is the failure this register exists to
prevent:

- **No live measurement of hook compaction exists**, and none can on this host.
- **No live measurement of wrap compaction exists either.** The four comparison sessions in `TURNCOUNT-RESULT.md` and
  the three in `run3` compared a hook that answered allow, plus the host's banner, against no hook at all.
- The +19,507 and +4,789 token differences between arms are model behaviour inside the same task, which
  `docs/TURN-TRACE.md` already concluded. They are not a saving, a cost, or anything about compaction.
- Every efficiency figure in the repository is **modelled from the trace corpus**. None is a live measurement.

**Open, and not yet settled:** in `run3` the rewrite was still enabled, the host reported `Changed: CommandLine` on
every call, and the recorded commands in the stream are nevertheless unwrapped, with no wrap state, no payload and no
marker anywhere for those sessions. Either the host reported a rewrite it did not apply, or it applied one and the
wrapped command produced nothing, which the pytest-sized outputs in those workspaces make unlikely. Distinguishing the
two needs the host's own log (which records only workspace paths) or one live session, and it decides whether the wrap
route is reachable from a rewritten command at all. Until it is settled, item 4 and item 5 of the live-session run book
are the first test of that route rather than a second measurement of it.

## Read-command pass-through

A read the agent will review in full is passed through byte-identical instead of being compacted, because eliding it
forces a re-read. The rule is `compactor.command_compaction_class`.

1. **Supported integration surface.** Every wrapped command. The class is decided from the command string before the
   output is touched, so it applies to `wrap`, `wrap --cmd-file`, and anything that reaches the wrapper.
2. **Actual invocation path.** `wrapper.run_wrapped_command` -> `compactor.command_compaction_class(cmd)` -> a `never`
   class passes the payload through unchanged (up to `command_aware_hard_cap_chars`). No separate switch; it is the same
   path for every host.
3. **Adoption requirements.** None beyond the wrapper being in the path. `command_aware_compaction` must be on, which it
   is by default.
4. **Correctness guarantees.** A recognised reader's output reaches the model byte-identical, so a read is never
   replaced by a summary that forces a second read. The guarantee is only as wide as the recognised names, which is the
   defect this entry records: the lists were POSIX-only (`cat|bat|head|tail|less|more|sed -n|awk|perl -n` and
   `rg|grep|egrep|fgrep|ag|ack`), so on Windows `type`, `Get-Content`/`gc`, `findstr` and `Select-String`/`sls` fell to
   "unknown", were compacted, and were re-read.
5. **Total overhead.** A regular expression per command segment. No file reads, no state, no model calls.
6. **Measurable benefit.** On POSIX: the token difference between the compacted form and the raw read for each read
   command, measured in the p08 traces. On Windows, **nothing was measured before the fix** - the cost below is inferred
   from the classification path, not observed in a run. What is established: `type`, `Get-Content`/`gc`, `findstr` and
   `Select-String`/`sls` matched neither list, so they classified "unknown" and were compacted. What follows from the
   code rather than from a trace: a compacted read is elided output the agent then has to re-read, so the read pays
   compaction and then pays retrieval. What would settle it as measured: one Windows run over the p08 traces with the
   old lists, comparing tokens for a read command against the raw form. Until that run exists, this entry states an
   inferred cost and says so.
7. **Explicit abandonment criteria.** If a recognised reader's output is never reviewed in full by the model, the class
   is wrong for it and the name comes off the list. If `command_aware_hard_cap_chars` caps a read below the size the
   agent needs, the cap is the thing to raise or the class is meaningless for that command.
