# Unresolved-risk register

What is still open, and what would close it. Statuses follow the implementation register: `REPRODUCED`,
`PARTIALLY_FIXED`, `CONTAINED`, `BLOCKED`, `NOT_YET_INVESTIGATED`.

## Where things stand after 19 December 2026

In plain words, and without softening.

- **Wrap compacts, and the model can use the pointer.** Proven: the wrapper replaces a large output with a bounded form,
  a marker and a handle, and the task is still answered correctly.
- **Automatic compaction is unavailable on this host by contract.** Proven: Antigravity 1.6.1's hook protocol lets a hook
  add a note and gives it no way to replace what the model is shown, so nothing runs automatically there.
- **On ordinary tasks the mechanism saves nothing, because there is nothing to compact.** Measured twice, on two
  different tasks, with the wrapper recording no compaction at all in either.
- **On the one task where compaction was substantial, the session cost more.** Measured once: 39,572 characters removed,
  and 1,983 more tokens than the bare session, because the model fetched the elided content back.
- **Nothing in this repository is a live measured saving.** There is none. The numbers in the older result documents are
  measurements of earlier builds on other hosts, and the register says so where they appear.

## Open findings (13 REPRODUCED, not yet fixed)

| Finding | Risk | Phase |
| --- | --- | --- |
| B3 rerun-delta | identical `FAILED id - message` is treated as identical output, so changed assertion values are collapsed | Phase C |
| B4 adapters | stderr merged into the text, error inferred from stderr presence, no exit status or tri-state outcome | Phase C |
| B5 adapters | session id falls back to the literal `default`, so state collides across workspaces | Phase C |
| C7 injection scan | 200,000-character cap, and a clean scan proves nothing | Phase C |
| C8 secret scan | same cap, warn-only after exposure | Phase C |
| C9 rate limit | bare `429` and `rate limit` in source text raise the warning | Phase C |
| C10 latency log | trim is read-modify-write without a lock, so concurrent lines are lost | Phase C |
| C11 style note | the note can arrive twice (hook path plus `style-note`) | Phase C |
| C16 extended firewall | lexical rules flag quoted text | Phase C |
| C18 editguard | a legitimate test addition raises the tampering notice | Phase C |
| C19 MCP payload | every result carries the payload twice (content and structuredContent) | Phase D |
| D1 retrieve | unbounded recovery path beside the bounded `artifact` command | Phase D |

## Contained, not solved

- **C15 tables**: table row-elision is disabled, which is containment. A lossless structured-data view is Phase C
  work. JSON is now whitespace-only, which is lossless but rarely earns its place.
- **C12-C14**: fixed by removing the lossy transform, not by making it safe. Any future structured-data optimizer
  must preserve exact numeric literals, exponents, escapes, Unicode, array order and key order.

## Known limits inside fixed findings

- **A5**: the CJK point estimate runs low (500 for ~2,000-3,000 real tokens). The interval catches it only across
  classes. No exact tokenizer path is implemented.
- **A7**: identity is the canonical path, so a moved workspace becomes a new project. A repo-identity (remote URL)
  would be better.
- **A4**: the README and config help use the new key; old notes and blog posts still use the old name.
- **C3**: registry identity is resolved from the command line only. Inherited env vars beyond the two recognised
  ones, `pip.conf`, `.npmrc`, scoped registries, workspace configuration and registry precedence are **not** yet
  handled; an unknown registry should mean no network, and that is not fully true yet.
- **C4**: `--trust-config` is per invocation, so a user who types it reflexively re-opens the risk.
- **C20 (new, OBSERVED_STATIC)**: the Cursor hooks documentation fetched 13 Dec 2026
  (https://cursor.com/docs/hooks) documents `permission`, `user_message`, `agent_message`, `continue` and
  `failClosed`, and does not document `modified_output`, which the Cursor adapter emits to replace a tool result.
  Either the field works undocumented or Cursor compaction is a no-op. Needs a live check.

## BLOCKED

- **F1 live host verification** (all five hosts, every `L` cell of the host matrix). Steps to unblock: on a
  disposable home, `hookbrake install --<host>`, run one benign tool call whose output exceeds 10,000 characters,
  and record what the model sees (and, for Gemini, that the deny-as-replacement path does not report the tool as
  failed). Requires a host binary and a signed-in account; neither exists in this environment and installing one
  spends the maintainer's plan quota.

## NOT_YET_INVESTIGATED (reopened after maintainer correction)

`usage`, `history`, `progress_channel`, `dynamic_tools`, `poll_control`. The surfaces looked at so far are in the
implementation register's matrix, with URLs. `usage` is the one that matters next: Claude status line, `codex exec
--json` and Gemini `--output-format json` all report token usage, and `usage.py` can already hold it.

## Verification gaps

- **The editguard flake.** `tests/test_editguard.py::test_full_mode_rewrites_bash_and_guards_patch` failed once in a
  full-suite run on 13 Dec and passed in 15 consecutive isolated runs and 3 full runs after. Cause not found. It
  launches a subprocess with `env = dict(os.environ, ...)`, so inherited environment is the first thing to check;
  the next failure will carry stdout/stderr in the assertion message once that instrumentation is added.
- **Property-based, adversarial, concurrency and cross-platform tests** are not yet written for the wrapper
  candidate pipeline, the adapters or the state store.
- **No end-to-end task-quality harness.** Session-level savings cannot be claimed without one.

## B1 (PARTIALLY_FIXED)

The buffered path now meets the review's requirement: complete candidates built before the decision, five numbers
recorded separately, signed net measured on the emitted bytes, rejected candidates recorded with their negative
net, and a class-aware admission bound with the guardrail (narrow comparison only when the whole payload stays in
the baseline's content class). **Open:** the streaming path has the same logic but no passing acceptance test. With
the cutoff pinned low the addition is still admitted inside the tail's own saving, so the fixture has to make the
tail's saving smaller than the addition before the test can tell the two behaviours apart. Until that test exists
the streaming path is untested, which for the wrapper is the half most likely to be silently wrong.

## Streaming emission (FIXED_TESTED on 13 Dec, risk recorded)

Three defects in `_run_stream`, all present in the pinned baseline `df5e974` and therefore in every session that
used stream mode. Fixed in the commit that carries this entry; `tests/test_stream_invariants.py` pins the property
and was written red on the unmodified code first.

- **The held digest covered the whole buffer, not the held remainder.** After crossing the cutoff the wrapper
  digested `combined` and appended it after the bytes it had already flushed, so the streamed prefix reached the
  model twice. Measured on the unmodified code with a chunked child (9,108 chars, pause, 31,172 chars; cutoff
  12,000): 33,724 chars emitted for a 40,280-char original, and a unique token at position 0 appeared twice. This
  is a token **waste** as well as an accounting error: the digest spent tokens summarising text the model already
  had, and the recorded saving was inflated by exactly the duplicated prefix.
- **Crossing the cutoff dropped the held remainder when compaction was off.** `crossed` was set by the cutoff
  check, but the emitting block was gated on `if crossed and compact`, so nothing wrote the tail. Measured on the
  unmodified code with `compact=False`: 9,017 chars emitted for a 40,280-char original; 31,372 chars of command
  output never reached the model, and only the artifact pointer did. Reachable from the CLI, since `cli.py`
  passes `compact=not args.no_compact`.
- **The recorded saving was floored and did not match the wire.** `chars_saved += max(0, len(combined) - streamed -
  len(emit_text))` subtracted the streamed bytes while the emitted tail still covered them, and the marker bytes
  were never counted. Measured: recorded 6,627 against 6,460 actually saved; and 9,201 against 9,036 after the
  duplication was fixed but before the marker was counted.

What the tests now assert: with compaction off, stream mode is a byte-identical passthrough (no marker, nothing
dropped); with compaction on, the already-flushed prefix appears exactly once and the held tail does not contain
it; and the recorded saving equals `len(raw) - len(emitted)` exactly, signed. The hold path is held to the same
invariant rather than assumed safe, because "the buffered path cannot do this" was the assumption that failed here.

Remaining exposure, recorded rather than implied: the invariant is proven for text outputs and for the fixtures
above, not for binary output, non-UTF-8 bytes or interleaved stdout/stderr (which stream mode merges by design).
`hookbrake.profit` still clamps a saving to zero (`max(0, chars_before - chars_after)`), which is the same
flooring the review rejected; it is on the A2 item, not fixed here.

## Net-benefit controller (PARTIALLY_FIXED)

`src/hookbrake/netbenefit.py` replaces the fitted cost-ratio gate's decision shape with a bound comparison: a
conservative lower bound on saved tokens against an upper bound on cost, admitted only above the safety margin.
Three terms carry a value because they can change the sign:

- exposures K (default 1, recorded as an assumption until usage data exists);
- recovery cost, `P(retrieval) * tokens + P(rerun) * tokens`, charged as an upper bound;
- estimation uncertainty, the wide token bound, never a point estimate.

The other terms are named and default to `UNKNOWN`, and `UNKNOWN` rejects the candidate with the term named. It
does not become zero. That is deliberate and it means the controller as landed rejects most real candidates: it is
wired as a **shadow pass** (`net_benefit_shadow`, default off) that records its verdict in `metrics` without
changing what is emitted, because four of its terms cannot be bounded from inside the wrapper yet:
`extra_model_calls`, `extra_tool_calls`, `polling`, `host_capability`. Until they carry values it cannot take the
decision itself, and flipping it authoritative now would silently disable compaction for every user.

Still open, by file and line so they cannot disappear:

- **Repo-wide sweep for the `crossed` shape** (a flag set independently of whether its consuming branch runs).
  Only `_run_stream` has been checked. Not started.
- **`src/hookbrake/profit.py`** clamps removed (13 Dec). `x_factor` no longer floors the saved characters or the
  call count, and `gate()` no longer clamps the cost ratio with `max(0.0, ...)`. A negative ratio is now a domain
  violation: the candidate is refused with "outside the fitted model's domain" instead of being credited. The A2
  test that asserted `cost_ratio >= 0.0 and compact is True` was the clamp written down as a fix and was changed
  to the refusal; that is a test correction, recorded as such, not a test bent to match code.
- **`src/hookbrake/compactor.py:103-108`** `chars_saved` is signed (13 Dec). It floored at zero, so a payload that
  grew recorded no cost. Consumers (`audit.py`, `cli.py`) sum or print it, so a negative value now reads as the
  loss it is.
- **The fitted curve is still the live gate** (`profit_gate`), kept for comparison. Removing it is the next step
  once the controller can bound its terms.

### Definition of done for leaving shadow mode

The controller stays a shadow pass until all four of these hold. Stated now, while it is cheap to state:

1. **Every sign-bearing term returns a bound, from a named source.** `extra_model_calls`, `extra_tool_calls` and
   `polling` must come from the section 4 usage collectors (per-turn `Usage` on Codex, status-line JSON on Claude,
   the `stats` block on Gemini), not from a constant. `host_capability` must come from the host capability matrix
   with the version it was checked against. `calibration` must come from a measured token count on a corpus that
   includes CJK, not from a per-character factor.
2. **A recorded divergence window.** Shadow verdicts and live gate verdicts are compared over at least 200
   decisions on real sessions, with every disagreement attributed to a term value rather than to a bug.
3. **No permissive disagreement.** Zero cases where the controller admits a candidate the live gate refuses. A
   controller that is more permissive than the thing it replaces is the failure mode this work exists to remove.
4. **The flip is one commit** that changes this paragraph and the line below, so the change of authority is
   visible in history rather than implied by a flag default.

### The fitted curve is still the live gate

`profit_gate` (the fitted cost-ratio model in `profit.py`) still decides what is emitted. It now refuses
out-of-domain extrapolation instead of clamping it, but it is still the fitted curve. The controller replaces it
only at the flip described above.

### The `crossed` sweep

Swept `src/hookbrake/wrapper.py` for flags assigned in one branch and consumed in another: `crossed` (fixed: now
consumed on both the compaction-on and compaction-off paths), `compact_redirect` (assigned and consumed in the same
block), `_rok` (same block), `v2_unknown` (consumed by the `if compact and combined` branch that follows
unconditionally), and the three `compact = False` sites (each followed by an unconditional re-read of `compact`).
No other instance of the shape was found in that module. `cli.py`, `state.py`, `adapters.py` and the remaining
modules were not swept; that is recorded as unstarted rather than clean.

## B4 follow-up: the loop breaker now requires a host-reported outcome (FIXED_TESTED)

`circuit_breaker.py:235` decides `proven_success = rec.outcome == "success" or (bool(rec.post_git_hash) and not
rec.is_error)`. The second clause is the same reading the adapter had: a call whose outcome was never observed is
credited as a success, so the repeat loop goes uncounted. The new `outcome` field is recorded (cli.py passes it
through), but this consumer still uses the boolean.

Attempted fix and why it is not landed: making `proven_success = rec.outcome == "success"` and declining the check
when every repeated call has an unknown outcome breaks 11 existing tests in `tests/test_scenarios_from_threads.py`
(`TestRetryLoopFingerprint` and neighbours), which record calls with `is_error=False` and no outcome and assert that
the loop is blocked. Those tests encode the legacy path, so landing the change means migrating them to record an
outcome, which is a scoped change rather than an end-of-run patch. Reverted rather than pushed half-done.

Landed: `proven_success = rec.outcome == "success"`, and the legacy clause is gone. An unknown outcome stays
unproven, so repeats still count against the limit of three, which is what `tests/test_outcome_retry.py` already
pinned. I did not add the decline rule: the breaker does not treat unknown as success today, it treats it as
unproven and blocks conservatively, so a decline would have loosened a check that was already on the safe side and
would have contradicted three existing tests written deliberately for that rule. What was wrong was only the second
clause, and that is what was removed.

Adapter follow-up in the same commit: an explicit `isError: False` (or `success: True`) is host evidence, so it now
yields `outcome="success"` instead of `unknown`. Without that, the hook path's own envelope would have been read as
unknown and the conservative rule would have blocked legitimate repeats.

Test migration, with the classification the review asked for: one test,
`test_hook_result_with_no_error_counts_as_success`, was a **fixture that did not carry what a real envelope
carries** (it recorded `is_error=False` and no outcome); its fixture now records the outcome the adapter derives, and
its assertion is untouched. The other ten failures were caused by the attempted decline rule, not by the defect,
and disappear with the clause-only fix. New: `B4Consumer::test_boolean_without_an_outcome_no_longer_counts_as_a_proven_success`
pins the defect itself, blocking at the third repeat instead of crediting the calls as successes.

## Section 4: usage collectors (DOCUMENTED_UNVERIFIED, cumulative counting FIXED_TESTED)

`src/hookbrake/usage_collect.py` adds the cumulative ledger and the per-host parsers.

The trap the review named is closed by test, not by intention: `CumulativeLedger` returns the increment since the
last reading of the same counter, returns zeros for a re-read of an unchanged record, and counts a counter that went
backwards as a new record rather than a negative increment. `tests/test_usage_collectors.py` covers the double read,
the growing read, the reset, two sessions sharing no state, and unknown staying unknown in a delta.

Contract honesty: `HOST_CONTRACTS` records, per host, the surface, the field names, what the contract was checked
against and what wiring it would need, and every one of the three is `documented-unverified`. No host binary or
signed-in account was available in this environment, so none has been exercised against a live session. That status
is a fact the controller must respect: an unverified contract's output is treated as unknown rather than measured.

Open in this area:
- Wiring the collectors into a real session (status line file for Claude, `codex exec --json` for Codex, headless
  JSON for Gemini) is not done; only the parsing and counting are.
- The Claude status line reports the context window, not a billed split, so `fresh_input` stays unknown FROM THAT
  SURFACE. The split is not unavailable: a Claude Code session transcript carries it per reply in
  `message.usage` (`input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`).
  `ingest_claude_transcript` reads it. Status: documented from a measured third-party corpus (bough.run, Claude Code
  2.1.238, 76,801 lines) and from agentstrack.ai, NOT from vendor documentation and NOT verified here, so the
  contract stays documented-unverified.
- **The Claude transcript double-count trap**, found while checking that surface and now closed by test: one reply
  is written under several `uuid`s while keeping one `message.id`, with the usage figures repeated on every copy.
  Deduplicating by `uuid` still triple-counts those replies (the cited corpus measured 12.4M output tokens by `uuid`
  against 6.8M by `message.id`). `ingest_claude_transcript` deduplicates by `message.id`, and a record with no
  `message.id` is counted once by line index rather than dropped.
- Codex: `input_tokens` is inclusive of `cached_input_tokens` in both per-turn and cumulative blocks, so both are
  split before counting. A repeated cumulative block is counted once (ledger), and per-turn usage events are summed
  because they are already deltas.
- Nothing here has been compared against a provider bill. Until it is, these are per-record numbers, not a
  reconciliation.

## Host capability matrix (13 Dec)

`src/hookbrake/capabilities.py` records, per host and per capability, the status (`supported` / `absent` /
`not-yet-investigated`), the surface, what it was checked against, and how. The distinction it exists to keep: a
capability missing from a hook envelope is not a capability the host lacks. Codex cannot replace a tool result
through its hook but can inside `hookbrake wrap`, so its `replace_tool_output` is `absent` with that note; Cursor's
documented hook has no replacement field and no other surface has been checked, so it is `not-yet-investigated`
rather than `absent`.

`host_capability_term(host)` feeds the net-benefit controller: 0 for a host that can replace output in place (no
extra retrieval turn), `UNKNOWN` for one that cannot or one nobody has investigated. The test asserts that an
uninvestigated host is rejected by the controller with `host_capability` named, not assumed free.

Nothing in the matrix was exercised against a live host binary here. `supported` means "supported by a named
documented surface, version recorded", not "observed working".

## Reconciliation, defined so it can actually close (13 Dec)

Two separate checks, because only one of them needs a bill:

- **`reported_usage` (checkable now).** One recorded session, the provider's own usage output for that same session
  from a surface that exists (transcript, status line, headless JSON), and the collector's total against it with any
  difference explained term by term. This is the check that proves a collector.
- **`bill` (BLOCKED).** The collector's total against a provider invoice. Only meaningful on API-billed usage; on a
  flat-rate subscription plan there is no per-token bill, so this stays blocked with that requirement stated rather
  than quietly skipped. Its absence does not block the first check.

Also pinned by test: a transcript missing `cache_creation_input_tokens` (older version) yields `cache_write = None`,
`coverage = "partial"`, and `priced()` returns None. A session is never priced as if cache creation were free.

## Empirical terms for the controller (13 Dec) and what is still missing to produce them

`src/hookbrake/session_terms.py` turns session observations into the controller's measured terms: P(retrieval) as the
fraction of pointer sessions with a subsequent artifact retrieval, retrieval cost as a mean token size, extra tool
calls as retrieval calls per pointer session, extra model calls as the turns between the pointer and the next
substantive action. Each carries its sample size and is marked `empirical`, never `bound`. Below five pointer
sessions every term is `UNKNOWN` with the shortfall in the note, and the controller stays in shadow.

`controller_inputs` keeps `polling` unknown deliberately: the breaker counts repeats for its own purposes, but
nothing measures how many extra tool calls a compaction causes through polling yet.

**What is still missing before those terms can be produced from real sessions.** The observations the estimator takes
(`pointer_emitted`, `retrieval_calls`, `retrieval_chars`, `turns_after_pointer`) are not recorded anywhere yet. The
wrapper knows when it emitted a pointer but does not write an event for it, and it does not mark a call as an
artifact retrieval. So the estimator is correct and tested, and has no data source until two recordings exist:

1. a `pointer_emitted` metric when the emitted payload contains a recovery pointer or artifact path;
2. an `artifact_retrieval` mark on a call whose command reads `.hookbrake/artifacts/` or runs `hookbrake retrieve`.

Both recordings now exist (13 Dec): `pointer_emitted` is written for every decision, accepted or rejected, and
`artifact_retrieval` for every command that reads an artifacts path. What remains is samples: those rows are
produced only by real wrapper sessions, so the three terms cannot become anything but unknown until the wrapper has
been used. That is a dependency on the tool being used, not a defect in the estimator.

**Flip status in one line: no sessions, so no terms, so no flip.** The controller stays in shadow until sessions
exist, and the register will say that until it changes.

Sample size policy: the estimator reports a point value with a 95% Wilson interval from as few as three pointer
sessions, labelled `empirical-wide` below twenty. It does not stay silent until two hundred: a wide interval from ten
sessions is more useful at this stage than no number, and the interval's width is the honesty mechanism.

## Divergence window (started 13 Dec)

Every shadow decision now records both verdicts in one row: `decision` is the controller's verdict, and `reason`
begins with `live_gate=compact` or `live_gate=passthrough`. A row with controller `admitted` and
`live_gate=passthrough` is a permissive disagreement, and the definition of done requires zero of those. The flip
commit summarises the window from these rows.

## Reconciliation and harness (13 Dec)

`src/hookbrake/reconcile.py` compares a collector's total against the provider's own reported usage for the same
session, with three per-field outcomes: reconciled, different (with its delta), and NOT COMPARABLE when either side
is unknown. The third is the one that matters: an unknown field is never reported as a zero difference, because that
would call a session reconciled on a field nobody reported. The report records the session id and where the provider
side came from, and the check only means anything on a session the wrapper actually ran; a hand-made transcript
proves the parser, not the pipeline.

`src/hookbrake/harness.py` runs tasks through the wrapper, which also makes a harness run a legitimate source of the
`pointer_emitted` and `artifact_retrieval` rows the estimator needs. It measures tokens per successful task with the
failed tasks' tokens still in the numerator, so an arm cannot look cheaper by failing more; `compare()` carries the
failure counts alongside the ratio for the same reason. An arm with no successes reports `None`, not zero. Every arm
reports `provider_usage_tokens = None` until a real usage collector is wired into the same run: the token figures are
local character estimates, not an end-to-end provider saving.

Still open: no arm has been run with a live usage collector attached, so the harness has no reconciled number yet,
and its task set is a fixture rather than a benchmark of real work.

## Benchmark task set and the reconciled-run wiring (13 Dec)

`src/hookbrake/bench_tasks.py` holds twelve tasks across the section 10 categories (bug fix, feature, repo
exploration, refactor, test debugging, CI and DevOps, data processing, review, documentation) plus four negative
controls: a short output, a small log with one decisive error, a task whose success needs the full output, and a
legitimate retry. Each has a fixed starting state (`materialise`), a stated success criterion, and `score()` decides
pass/fail from the exit code and required substrings, so nothing is eyeballed. A test runs the controls through both
arms and asserts compaction changes neither the score nor the byte count meaningfully, because a control that
compaction alters is not a control.

`harness.run_arm` now takes `usage_collector` and `provider_usage`, so one arm produces a tokens-per-successful-task
rate and a reconciliation row against the provider's reported usage for the same run. A disagreement is appended to
the arm's notes rather than swallowed, and an arm with a collector but no provider surface records "reconciliation
not attempted" instead of implying it passed.

**What a first reconciled run needs, precisely.** The provider side must be a surface that reports usage for a
session we can point at. Claude Code is the only one of the five where that is a local file readable without API
billing (the session transcript, `message.usage` per reply). So the first reconciled run needs Claude Code installed
and signed in on the user's machine; it cannot happen here, because this environment has no host binary, no account
and no credentials, and signing in needs his browser and his plan. Quota: the pointer samples the estimator needs
(three for an interval, ten for a comfortable one) cost nothing, because the harness runs shell commands through the
wrapper with no model calls. Only the reconciliation arm costs quota: one Claude Code session with a single wrapped
command and a handful of turns.

## Token estimate: the class factor now drives the point estimate (13 Dec)

The review's example was a ~2,000-character CJK document estimated at 500 tokens against a real count of roughly
2,000-3,000. The cause was not the factor table, which had a CJK entry: `estimate()` computed
`max(len/4, token_runs)` and ignored the class factor entirely, so chars/4 was applied to a script where one
character is about one token. A factor of four wrong, in the permissive direction, on the number the gate decides
with.

Now `expected = max(ceil(len * k_exp), token_runs)` with `k_exp` from the class table, so the 2,000-character CJK
document estimates 2,400 tokens and the interval brackets it. ASCII is unchanged, because its factor is 0.25.

One existing test had to change, and the direction is recorded: `test_a5_cross_class_comparison_is_conservative`
asserted that a 1,120-character ASCII log was NOT smaller than 1,400 CJK characters, which was only true because the
broken point estimate capped the CJK lower bound at 350. With the fix the ASCII log really is smaller, so the
assertion is True now, and the guard is re-tested with a pair whose intervals genuinely overlap (a 70-character CJK
document against a 720-character ASCII one). The old test encoded the bug; the code was wrong.

The docstrings now say the interval is a heuristic interval from a factor table, not a mathematical bound.
Still open: no exact tokenizer is available offline, so this remains an estimate; the CJK factor is a bracket, not a
measurement, and it should be replaced by a measured count on a real CJK corpus.

## Directive sections 6 and 7 step 5: repository structure and pre-fix reproduction (13 Dec)

**Section 6, repository structure.** `.gitignore` and `.gitattributes` are both present on the branch and neither has
ever been deleted: `git log --diff-filter=D -- .gitignore .gitattributes` returns nothing across the whole history,
`.gitignore` dates from the initial commit (9b4f190) and `.gitattributes` from cbc1a9c. The omission the directive
describes happened in the independent repackaged ZIP, not on this branch, so there was nothing to restore.

**Section 7 step 5, reproduce the defects against the pre-fix revision.** `tools/reproduce_directive_defects.py`
takes a source tree and reports the three defects. Run against the pre-fix commit `5dbdd16` and against the fix
`fc66152`:

| defect | at 5dbdd16 (pre-fix) | at fc66152 (fixed) |
| --- | --- | --- |
| number and string lexemes | 1.5000 -> 1.5, 1e-7 -> 1e-07, -0 -> 0, the 29-digit decimal truncated, the unicode escape decoded | all preserved byte for byte |
| NaN recovery value | `Recovery(0.1, nan, 0, 0).bound()` returns nan with no reason | rejected: "retrieval_tokens is nonfinite" |
| NaN safety margin | `decide(..., safety_margin_tokens=nan)` ADMITS, reason "benefit >= 16000 tokens clears cost <= nan tokens by nan" | rejected: "invalid safety margin (nan)" |
| artificial trailing newline | a command printing abc with no newline emits 'abc\n' | emits 'abc' |

The NaN row is the one worth reading twice: the pre-fix controller did not merely tolerate a NaN, it admitted the
candidate and printed a reason containing nan in both the benefit and the cost. The defect is reproduced rather than
asserted.

**The defect's own written evidence.** The pre-fix `compact_json` docstring said, in the shipped source: "Number
lexemes are re-serialised, so 1.50 becomes 1.5; the value is unchanged." The behaviour was documented as acceptable
by the code that had it, which is why the audit had to come from outside.

**Section 8, evidence for the independent implementation.** Its own record: 20 targeted tests passed, the complete
regression suite timed out and was never verified, nothing was pushed or merged. The full-suite result at fc66152 is
the first complete-suite evidence this patch has had; it should not be read anywhere as previously green.

**Open, added 17 December: MCP delivery on Antigravity is unproven, and one path could overturn the stage 1 FAIL.**
The authorised probe (`797b12d`, see [../STAGE1-PROBE.md](../STAGE1-PROBE.md) and the implementation register) found the
host accepts the registration and then shows no hookbrake tool in the session's 60-tool inventory, with no spawn
attempt in its log. Classified FAIL as non-discovery under the tested configuration. What remains unresolved is the
host's lazy dispatch path: `call_mcp_tool(serverName, toolName, arguments)`, which the host's changelog says `agy acp`
uses to load client-configured servers on demand. If print mode does the same, the FAIL measures where we looked rather
than what the host can do. Settling it needs one more authorised session (approval A in
[../APPROVALS-stage1-followups.md](../APPROVALS-stage1-followups.md)); a free `agy acp` startup (approval B) would show
only whether the process is ever spawned. Neither is authorised. Consequence while this stays open: stage 2 (adoption)
cannot run on this host, because a stage 2 run here would count zero calls and measure the discovery gap.

**Updated 18 December: approval A ran and returned FAIL, but the registration was malformed.** The session (21 steps,
44,573 tokens) found no MCP tool in the inventory and the model reported the tool unavailable after investigating the
host's own documentation; the host log shows no spawn attempt. The defect: `--env` was placed after the server name, so
the host stored the env pairs as command arguments, and `hookbrake.cli mcp --env …` exits with "unrecognized
arguments". The server could not have started. So the FAIL holds for what was tested and does not settle what a correct
registration would do. Tooling fixed (`registration_argv`, `config_with_env`, tests); a corrected session (A2) is
prepared and not authorised. Full record: [../STAGE1B-RESULT.md](../STAGE1B-RESULT.md).

**Closed 18 December: delivery works, lazily.** A2 (corrected registration, one session, `5f83ab4`) returned PASS. The
host wrote tool descriptors to `~/.gemini/antigravity-cli/mcp/hookbrake/` and the model reached the server through
`call_mcp_tool` with `ServerName: hookbrake`; the output was HookBrake's own destructive-rm verdict. The earlier FAILs
are therefore scoped to eager injection, not to the host's ability to load MCP servers. Adoption, invocation by choice
and savings remain unmeasured and unauthorised. Record: [../STAGE1B-RESULT.md](../STAGE1B-RESULT.md).


## Added 18 December: the one-rule pass, and what it exposed

Seven findings from the verifier merge, the duplicate-logic repairs and cohorts 7 to 9. Each is recorded with what
closed it, or with what is still open. Detail: [one-rule-pass.md](one-rule-pass.md),
[duplicate-logic-survey.md](duplicate-logic-survey.md), [p11-holdout8-result.md](p11-holdout8-result.md),
[p11-holdout9-result.md](p11-holdout9-result.md), [index-net-costing.md](index-net-costing.md).

| Finding | Status | What closed it, or what would |
| --- | --- | --- |
| Two preservation gates with one name and two bodies, which disagreed on cargo panics and Jest diffs | FIXED `b1aa9ce` | `invariants.verify("diagnostic-facts")` runs the loss definition; the candidate path calls it. Old path removed |
| The location check was all-or-nothing: five of seven places surviving passed | FIXED `189282d` | per-place check with the shared disclosure escape; calibration test on every cohort fixture |
| A traceback frame could not match its own original (`path:12` against `File "path", line 12`) | FIXED `189282d` | `_place_carried` compares path and line, not one spelling |
| Passing-test progress lines counted as places (59 false losses on a one-failure log) | FIXED `189282d` | `_PASSING_LINE` excludes them; caught by the calibration test |
| `CHARS_PER_TOKEN` defined five times, with three rounding treatments | FIXED `189282d` | one constant in `units.py`; `test_one_constant` fails on a second definition. No published figure used a wrong divisor |
| `completeness.SHAPES` was a second shape list, seven of whose classes the loss definition could not see | FIXED `189282d` | one list in `coverage`; identity asserted by test |
| `retrieval.resolve` and `artifacts.meta` answered "which artifact is this" with two rules | FIXED `189282d` | `retrieval.canonical_handle` is the rule; legacy spellings resolved as data |
| The scoring script kept its own loss list and disagreed with the definition on three lines | FIXED `30c9593` | it asks `extraction_coverage`; on those lines it was right once (a dropped frame) and too strict twice (whole-line matching) |
| The disclosure rule accepted "retrieve by identity" as a route, so an index with no handle counted as disclosed | FIXED `b525872` | a route means a named handle; the raw index is refused and the routed one is scored |
| The controller's decline reason reported an unsafe refusal as a gain-floor miss | FIXED `b525872` | three distinct reasons: nothing built, every candidate refused, verified but too small |
| **The indexed candidate is a net loss on every file where the model needs the detail** | **OPEN** | costed in [index-net-costing.md](index-net-costing.md): -314, -368, -288 as shipped. Closing it means event-indexing the artifact so one retrieval is bounded (+1,521, +510, +1,132), which needs its own cohort |
| **The controller cannot tell a triage read from a diagnostic one** | **OPEN, policy** | recorded behaviour, no preference built in. The index pays in case A and costs in case B; the choice is the user's |
| **Whether a model reading an index answers as well as one reading the render** | **SPECIFIED, NOT RUN** | see the experiment below. Needs a live session and a spend approval; neither is authorised |
| Four timing tests measure wall-clock and fail under parallel load | CONTAINED `5e1c0fc` | marked `timing`; parallel runs deselect them, they still run by default and serially |


## Specified but unrun: does an index answer as well as a render?

This is the assumption the whole index branch rests on. It cannot be tested offline, so it is written down rather than
left as a gap for someone to find later. **Nothing here authorises it.**

**Question.** Given a failing test log and a question about the failure, does a model that reads an index (and can
retrieve one event) answer as accurately as a model that reads the event render?

**Design.** Two arms, same four cohort-10 fixtures, same model, same tools, same prompt:

- arm R: the event render as the tool result, no retrieval available;
- arm I: the routed index as the tool result, with `hookbrake retrieve <handle> --event <id>` available.

Three runs per file per arm: 24 sessions. Blind scoring by a second model against a key built from the original, on
four items per run - the failing test's identity, the failing location, the expected and actual values, and the failure
message - plus a count of retrievals made in arm I.

**Cost.** 24 sessions. At the measured Antigravity cost (A2: 21 steps, 44,573 tokens), roughly 1.1M tokens of session
time, plus the scoring model's calls. Two hosts if the result is to generalise beyond Antigravity: 48 sessions.

**What would abandon the index branch.** Any of these, and the strategy is removed rather than tuned:

1. arm I misses the assertion values or the failure message in 2 or more of its 12 runs;
2. arm I's mean retrieval count exceeds one per run, which puts it in net case C or worse on these files;
3. arm I is wrong about the failing identity or location in any run.

**What would keep it.** Arm I matches arm R on all four items in every run, with at most one retrieval per run.

**Status.** Specified 18 December 2026. Not run, not scheduled, not authorised.

## Open: the index finds no files on Windows (evidence, not a diagnosis)

On the Windows runner (commit 6257408, job `windows-latest 3.12`), seven tests in `tests/test_overnight_semantic.py`
fail with `UNKNOWN` where the frozen oracle says `REACHABLE`. The product's own output carries the reason:

    [looked at 0 indexed files; source re-read; changed source declines]

"0 indexed files" is the load-bearing part: the index walked a fixture repository that has files and found none. If that
is what happens on a normal Windows checkout, then `ask`, `repo read` and `join` return nothing useful for every Windows
user, which is a larger finding than the test count suggests.

What has been ruled out: CRLF. On Linux, materialising the same fixture and rewriting every source with CRLF still
returns `REACHABLE`, so the parser is not line-ending blind.

What has not been established: why the walk yields nothing. `repoindex._walk` itself reads as platform-neutral (os.walk,
suffix filter, symlink check, ignored directories), so the next step is to run the walk on a Windows machine against a
known directory and print what it yields, rather than reasoning further from a Linux box. Until then this stays open and
is not to be closed by changing the test.

## Open: a redirect written against the previous token is not detected (18 Dec)

`wrapper._redirect_target` matches `>`, `2>` and `&>` only when whitespace precedes them, because the pattern starts
`(?:^|\s)`. `echo hi>out.txt` and `(echo a & echo b)>out.txt` are valid in both shells and are not recognised, so the
wrapper neither inlines the redirected file nor says the output went to one; the agent sees an empty result and re-reads.

This surfaced as a Windows test failure and is not Windows-specific: the same command is undetected on POSIX. The test was
changed to write the redirect the way a real command line does, `(echo a & echo b) > out.txt`, which is the honest fix for
the test - it was exercising a form the rule does not claim - but the rule's narrowness is now recorded rather than
implied.

The quoted form was a second, separate defect and is fixed: `cmd /c "echo hi > out.txt"`, the ordinary way to write a
redirect in cmd, returned the target as `out.txt"` with the shell's quote attached, so the wrapper looked for a file no
file is named and neither inlined the output nor said it had gone to a file. The bare-name alternative now stops at a
quote character, and `test_the_redirect_target_does_not_keep_the_shells_quote` pins it.

What would close the remaining case: decide whether the target after a closing bracket or a bare token is a redirect at all. Widening the
pattern changes what gets inlined on every host, and a false positive would inline a file the command did not write, so it
needs the shipped corpus to be re-run rather than a one-line change.

## Item 4, the model-visible path: FAIL on byte-identity, pass on retrieval and answer (19 Dec)

One authorised live session on Antigravity 1.6.0, model `gemini-4-hydrogen-high`, ledger `~/hb-live/item4b/probe.db`,
attempt 3, 88,838 tokens, 72.7 seconds, one agent turn. Status `overrun`: the session spent more than its 60,000
reservation, which is terminal for that ledger.

| # | Condition | Result |
| --- | --- | --- |
| 1 | the archived stream contains the payload HookBrake emitted, byte-identical | **FAIL** |
| 2 | the agent used the recovery pointer rather than re-running the command | pass |
| 3 | the answer came from the elided part | pass |

What happened, from the archived stream: the agent ran `hookbrake wrap -- python3 build.py`, received the compacted
payload (42,006 characters to 2,454) with its marker and handle `hb-8bbc3e2d2c84`, ran
`hookbrake retrieve hb-8bbc3e2d2c84 | grep -n "unit-41\|link"`, got back `601:unit 41 link completed, return value 137`,
and answered `unit=41 return=137`. The decisive line is in the elided region, which the offline test pins, so the answer
could not have been read from the compacted form.

Why condition 1 fails: the host delivers the payload with CRLF line endings where HookBrake emitted LF, and with its own
`Command exited with code 0.\n\nCommand output:\n` prefix. The same command run offline, in the same workspace, with the
same binary and the same home reproduces the payload exactly with LF. So the mechanism works and the host's transport
rewrites the bytes.

What this does and does not mean. It does not mean the model saw the wrong content: the content is identical character
for character and the retrieval worked. It does mean the claim "the archived stream contains the payload HookBrake
emitted, byte-identical" is false as written, and no report may make it. Two further limits on this run: one session is
not a rate, and the overrun means the reservation was sized from an estimate (10-15k) rather than a measurement.

What would close it: decide whether byte-identity across the host's transport is a requirement at all. If it is, the
comparison has to be made after normalising line endings and stripping the host's framing, and the register records that
as a defined normalisation rather than an excuse. If it is not, condition 1 should be restated as "identical after
newline normalisation", decided before the next session rather than after it.

Two defects in the evidence checker itself were found by this run and fixed in `a6bd08c`: it compared against the raw
NDJSON text, where the payload's newlines are escaped, so no payload could ever have matched; and it read the answer from
`text` fields when the host puts it in the terminal result's `response` field, so a correct answer scored as missing.

## The host delivers a tool result with CRLF line endings (19 Dec)

Measured once, on the item-4 session: HookBrake emitted a payload with LF, and the archived stream holds the same
payload with CRLF throughout and the host's own `Command exited with code 0.\n\nCommand output:\n` in front. The same
command run offline, in the same workspace, with the same binary and home, reproduces the LF form exactly.

**What it does not invalidate:** the model-visible content. Every character of the payload is there, the recovery handle
resolves, and the agent answered from the elided part. Nothing was lost or changed in meaning.

**What it does invalidate:** any claim that the host delivers HookBrake's bytes unchanged, and any check that compares
them byte for byte without saying what it normalises. A future claim of that shape has to say which it means - identical
content, or identical bytes - because they are not the same statement and only one of them is true here.

**What would settle it:** one more session comparing a payload with and without CRLF in its own content, to see whether
the conversion is a transport-wide newline translation or a terminal-capture artefact. Until then this is one
observation, recorded as one observation.

## Item 5, the duplicate and the collapse: FAIL (19 Dec)

**The duplicate spans two host calls in one pinned wrapper session**, because a single call did not fit inside the
machine's call limit; that qualifier belongs in the same sentence as the result, not in a footnote.

One item, two host calls, model `gemini-4-hydrogen-high`, ledger `~/hb-live/item5f/probe.db`, attempts 3 and 4. Usage:
14,628 and 68,869 tokens, 83,497 in total, both inside the 90,000 reservation that run was sized with. Both are wrap
measurements, not hook ones. The re-run under the flags-as-hypothesis directive reserves 100,000, sized from that
measurement; the 90,000 above belongs to the run that produced the FAIL, not to the run that follows it.

| # | Condition | Result |
| --- | --- | --- |
| 1 | a genuine duplicate in the host's trace | pass |
| 2 | collapsed into a reference | **FAIL** |
| 3 | the answer reports both timings and whether they differ | pass |
| 4 | the host's usage field | **checker defect, not a result** |

Condition 2 fails because the reference path is gated on the host-contract flags, which are off by default because the
host's behaviour is unverified. Item 5 exists to verify that behaviour, so as configured it cannot observe a collapse:
the item is circular by construction. `docs/audit/host-contract-flags.md` sets out the two ways to close it and what each
would and would not establish.

Condition 4 was scored as missing by the evidence checker while the ledger reconciled 68,869 tokens from the same
stream. The checker looked for flat counters with a regex; the host puts them in the terminal result's `usage` object.
That is an instrument fault, recorded as one, and the checker now reads the stream the way the ledger's reconcile does -
tested against a real archived stream, not a fixture written to match the checker.

What this item establishes: a repeat of the same command in the same pinned wrapper session produced a full output
rather than a reference, on this host, with the flags off. What it does not establish: that the host would retain the
output if the reference were emitted, or that the reference path is broken. The first is untested and the second is not
what was measured.

## Item 5 under the flags-as-hypothesis directive: VOID, no evidence either way (19 Dec)

**The duplicate spans two host calls in one pinned wrapper session**, because a single call did not fit inside this
machine's call limit; that qualifier belongs in the same sentence as the result, not in a footnote.

Run: `~/hb-live/item5g`, build `0067eb7`, model `gemini-4-hydrogen-high`, attempts 3 and 4. Usage 14,814 and 64,058
tokens, 78,872 in total, each call inside a 100,000 reservation sized from the measured 83,497. Both are wrap
measurements, not hook ones.

| # | Condition | Result |
| --- | --- | --- |
| 1 | a genuine duplicate in the host's trace | pass |
| 2 | collapsed into a reference | **no reference emitted** |
| 3 | the answer reports both timings and whether they differ | pass |
| 4 | the host's usage field | pass, 64,058 read from the terminal result's `usage` object |

**Why this is void rather than evidence against the flag.** The four reference flags were written into the workspace's
own `hookbrake.toml`, but that file cannot carry them: none of the four is in the config loader's known boolean fields,
so `load_config` ignores them as unknown keys. The session's own stream shows the warning twice, and `load_config` run
offline over the same file returns all four `false`. The session therefore ran with the flags off, which is the state the
previous FAIL was recorded in: no reference is emitted because the reference path was never enabled, not because the host
refused one.

This is a wiring defect in the probe harness, recorded as one. It is the third row of the pre-registered table in
`docs/audit/live-session-runbook.md`: the flag is untested by this run.

**What would make the item testable.** The flags have to reach the loaded config. That is not a harness detail, because
the only config surfaces are the user's global file and a repo-local file that a cloned repository supplies, and repo
booleans may only be set to `true`: adding these four to that set would let a cloned repo switch on reference emission
for its own sessions. The choice is the supervisor's, and the two shapes are (a) add them to the known booleans under the
existing repo-tightening rule, or (b) an operator-only override that a repo file cannot set. Nothing is changed pending
that decision.

**Cost, stated plainly:** 78,872 tokens were spent and produced no evidence either way. The reservation held; the
measurement is real; what it measures is a session with the flags off.

## Item 5, fourth run: VOID again, and the item cannot test the flag even with it on (19 Dec)

**The duplicate spans two host calls in one pinned wrapper session**; that qualifier belongs in the same sentence as the
result, not in a footnote.

Run: `~/hb-live/item5h`, build `ba12541`, model `gemini-4-hydrogen-high`, attempts 3 and 4. Usage 14,665 and 57,086
tokens, 71,751 in total, each call inside a 100,000 reservation. Both are wrap measurements, not hook ones. No reference
was emitted. Conditions 1, 3 and 4 pass; condition 2 is a no.

**The flags did not reach the wrapper inside the session.** The product's own delivery store in that workspace records
both deliveries as `availability = unknown`, `availability_basis = assumed-from-delivery`. That pair is written only
when `host_retains_delivered` is false in the process doing the deduplication, so the wrapper ran with the contract off
even though `HOOKBRAKE_HOST_CONTRACT` was set for the session. The pre-flight passed because it reads the config back in
a process I start directly, not in a process the host starts: the override is in the environment I hand the host, and
the host does not pass it on to the command it runs. Same fault shape as the three before it - the check ran somewhere
other than where the thing it checks runs - and this time the product's own record caught it.

**The item also cannot produce a collapse with the flags on.** Its two calls print different text (`cold 200000 bytes in
0.000213s` and `warm 200000 bytes in 0.000136s`), and the store holds two different content hashes. Collapse is
content-identical only (`session_dedup.decide`: `SIMILAR` and `CHANGED` both emit the original), so a duplicate of the
*command* is not a duplicate of the *payload*. Item 5's frozen input makes the second output differ from the first by
construction, which means the item's premise never matched the mechanism.

Verified offline, same wrapper and same override, with a payload that is actually identical: the second call emits
`[hookbrake: identical to the payload delivered earlier in this session (delivery 1, 18 chars)]` and the store records
`availability = available`, `availability_basis = host_reported`. The mechanism works when the contract is on and the
payload repeats; nothing in any live run has yet put those two conditions together.

**Stopped.** This is the fourth void, and the supervisor's instruction is that a fourth void is a stop rather than a
retry: no further session runs without the user's word. What would have to change before a fifth run is worth its cost,
and both are decisions rather than harness work: (1) a way to get the contract into the host's child process, which is a
transport question and not something the wrapper can arrange from inside, and (2) an item-5 input whose two runs produce
an identical payload, which is a different task from the one the item was written around.

## Item 5 is BLOCKED, not failed, and not pursued further (19 Dec, supervisor's decision)

Item 5 is closed as **blocked**. It is not a fail, because no run has yet put the two things it needs together, and it is
not pursued further: the supervisor's decision is that it waits on the transport question and that the transport change
is not built unless the user asks for it.

**Two independent reasons, either of which alone would block it.**

1. **The override does not reach the host's child process.** `HOOKBRAKE_HOST_CONTRACT` is set for the session, and the
   host does not pass its environment on to the command it runs, so the wrapper inside the session loads the contract
   off. The evidence is the product's own delivery store: it records `availability = unknown`,
   `availability_basis = assumed-from-delivery`, which is written only when `host_retains_delivered` is false in the
   deduplicating process. A pre-flight run in a process the agent starts cannot see this; the proof has to come from
   inside the host's execution.
2. **The item's input makes the payloads differ by construction.** Its two calls print `cold 200000 bytes in 0.000213s`
   and `warm 200000 bytes in 0.000136s`, two different content hashes. Collapse is content-identical only, so a repeat of
   the command is not a repeat of the payload, and this item would emit no reference even with the contract on.

**What item 5 did establish, which stands on its own.** With the contract on and a genuinely repeated payload, the
collapse works end to end: verified offline on 19 December with the same wrapper and the same override, the second call
emitted `[hookbrake: identical to the payload delivered earlier in this session (delivery 1, 18 chars)]` and the store
recorded `availability = available`, `availability_basis = host_reported`. That is a test of HookBrake's plumbing under an
assumed host contract, not evidence about the host.

**Running total, unchanged by this entry:** see below. Item 5's four runs are part of it.

## The host updated itself mid-programme: 1.6.1 at 07:14 on 19 December (found offline)

The `agy` binary was replaced at 07:14 today, during the programme, without notice. Everything measured before that time
was measured on an earlier host, and two things changed with it.

**The hook stopped running.** The workspace's `.agents/hooks.json` is loaded - the host's own log says
`loaded 1 named hooks from 1 hooks.json file(s)` at 10:11:46 - and never executed: the agent ran `run_command` six times
in that session and the hook recorded nothing. The hook's own records stop at 06:57, the last session before the update,
and 51 of them exist. The three candidate causes were settled offline: the baked interpreter works (the exact command
returns `{"decision": "allow"}`, exit 0, and writes `state.db` under three interpreter and path combinations); the host
loads the file; and what remains is the host's own change. Its notes for 1.6.1 say workspace-local hooks now load *after
trusting a folder*, and its state file records no trusted workspaces at all. Its binary also carries the strings
`Ignoring hooks of plugin %s: hooks.json $schema is %q, want %q` and `fail-closed plugin hooks at %s require Agent
Plugins spec v1.1`, with the schema at `https://agent-plugins.org/schemas/1.1.0/hooks.schema.json`.

**What that means, stated as a decision rather than a fix.** The three routes are (a) a global install into
`~/.gemini/config/hooks.json`, which the changelog names as the shared path, and which breaks this programme's own rule
that the hook file lives only inside a throwaway workspace and no global host configuration is touched; (b) trusting the
workspace through the host's own mechanism, which is a session-level action on the user's machine; (c) installing as a
plugin with a `plugin.json` declaring the Agent Plugins 1.1.0 `$schema`. None is a schema-version patch to the install,
and each changes what "install" means for a user, so the choice belongs to the supervisor. Nothing has been changed.

**Usage accounting across the boundary.** The arithmetic is unchanged on both sides of 07:14: in the streams, `total` is
`input + output` and `cache_read` is reported separately, checked on yesterday's attempts 3 and 4 and today's 7 and 8. But
1.6.1 changed `read_file` to omit the `<line>:` prefixes by default and turned on multimodal reading by default, so the
same task consumes a different number of tokens on either side for reasons that have nothing to do with HookBrake.
**Figures from before 07:14 and after it are not comparable**, and nothing in the register adds them together.

**Recorded in the tool.** `tools/adaptive_run.py` now stamps every comparison row with the host's own version and refuses
to pool a set that spans more than one, with `summarise` returning `comparable: false` and a note naming the versions;
`tests/test_adaptive_run.py` pins both the single-version and the mixed case.

## The plugin works: the hook now executes on 1.6.1, and its output is what the host rejects (19 Dec)

The workspace plugin is the route. `.agents/plugins.json` carrying `{"plugins": [".agents/plugins"]}` is what makes the
host see it, and with that in place the host's own log shows HookBrake being executed:

    W1219 10:56:37 spec_protocol.go:337] Agent Plugins PostToolUse hook "exec './hookbrake-hook' 'hook' '--harness
    'antigravity'" wrote invalid output and is ignored: neither additional_context nor decision

So on 1.6.1 the sequence was: a plain `.agents/hooks.json` is loaded and never executed; a plugin is executed; and a
plugin that is not listed in the workspace's `plugins.json` is not seen at all. That is the discovery answer, and it
stays inside the workspace: no host-level registration, nothing in `~/.gemini/config`, and removing the plugin directory
plus its index entry uninstalls it.

**What is left is the output contract, not the install.** A PostToolUse handler in the Agent Plugins 1.1.0 protocol must
write either `additional_context` or a `decision`; HookBrake's hook writes the wrapper's own decision object, which that
protocol does not accept, so the host runs the hook and ignores what it says. The pre-tool side is accepted (`{"decision":
"allow"}` is exactly the shape the schema defines).

**And the arm proof still refuses, for an instrument reason.** The hook executed, and it left no delivery record in
`~/.hookbrake`, because the spec-protocol invocation does not reach the path that records deliveries. The proof's mark was
written for the wrapper path, not for this one. That is the sixth instrument fault of the day and it is mine: the thing
that ran and the thing I looked for were different things again.

**Attempts 11 and 12** (`measure-then-change#p2`): native 30,732 total (fresh 26,801, cached 71,991, output 3,931),
proven native; hookbrake 30,595, hook executed, output ignored, no record, so its number is not the arm's and there is no
pair from it.

**What it would take to measure on this host**, which is the write-up the supervisor asked for if the arm is refused
again: (1) the PostToolUse handler must emit the protocol's own output (`additional_context`, or a decision), which is a
change to the Antigravity adapter's output mapping and not a test fix; (2) the arm proof needs a mark this path actually
produces - the host's own hook-execution line, or a record the spec-protocol path writes - because the delivery store is
not written on that path. Both are offline work. Nothing further runs on this host until they are done.

## Antigravity 1.6.1 gives a hook no way to replace a tool result (19 Dec)

This is the finding that decides whether a savings measurement is possible on this host at all, and it is a contract
fact rather than an instrument fault.

The Agent Plugins 1.1.0 hooks schema defines `postToolUseOutput` as an object with exactly one property,
`additional_context` (a non-empty string) and `additionalProperties: false`. There is no field for replacing the tool
result. `preToolUseOutput` is only `{"decision": "allow"}` or `{"decision": "deny", "reason": ...}`. So on 1.6.1 a
HookBrake hook can add a note to the conversation and cannot shorten what the model is shown. HookBrake's whole savings
claim rests on replacing the payload; on this host build that surface does not exist.

The old Antigravity workspace file allowed it, which is why the earlier sessions on this host produced compaction. The
1.6.1 plugin protocol does not.

**What was changed, and what it fixes.** The post-tool path used to return an empty JSON object, which the host logs as
`wrote invalid output and is ignored: neither additional_context nor decision` - the hook ran and said nothing. It now
returns `{"additional_context": ...}` when it has something to say and no output at all when it does not, which is the
schema's own shape; a test checks the emitted object against the schema's requirements rather than against our
expectation of it. That makes the hook valid. It does not give it the power to compact.

**What a measurement on this host would take**, stated plainly: a host surface that lets a hook rewrite tool output. The
Antigravity CLI does not offer one in 1.6.1. A pair measured on this build would measure a hook that can only add a note,
which is not the product's claim.

## The arm proof's mark changed, on the supervisor's decision (19 Dec)

The proof used to look for a delivery record in HookBrake's own store. The Agent Plugins path never writes that store, so
on 19 December it refused a session in which the host's log shows the hook being executed. The supervisor approved
replacing the mark with the host's own line: `host_hook_marks` counts occurrences of `hookbrake-hook` in the host's CLI
log, and a hookbrake-arm session passes if that count rises, while a native-arm session is refused if it does.

Why it is a better mark: it is written by the host, so HookBrake cannot produce it by accident, and it exists on the path
that actually runs. The delivery-store count stays as a secondary signal and the proof records which one decided
(`decided_by`). The earlier refusals of 19 December - attempts 8, 10 and 12 - were made under the old mark and are not
reinterpreted by this change; they stand as refusals of a session whose hook produced no record we could see.

## What Antigravity 1.6.1 can and cannot measure, stated once (19 Dec)

**The contract, from the published schema.** Agent Plugins 1.1.0 `hooks.schema.json`: `preToolUseOutput` is
`{"decision": "allow"}` or `{"decision": "deny", "reason": ...}` and nothing else; `postToolUseOutput` is an object with
one property, `additional_context` (non-empty string), with `additionalProperties: false`. **There is no field that
replaces a tool result.**

**Therefore.** Automatic compaction - HookBrake rewriting what the model is shown - is unavailable on Antigravity 1.6.1.
A hook there can add a note and cannot shorten the payload. The claim on this host is **wrap-only**: the documented route
`hookbrake wrap -- <command>`, which compacts inside the command the agent chose to run and needs nothing from the host's
hook contract.

**The boundary.** Before the 07:14 update the host read `<workspace>/.agents/hooks.json` and honoured a payload
replacement, which is how every pre-07:14 session on this host compacted. 1.6.1 loads that file and does not execute it,
executes a workspace plugin instead, and gives that plugin only `additional_context`. The capability did not shrink because
of anything HookBrake did.

**What a host would need for the automatic path**, and which hosts have it: a post-tool contract with a field that
replaces the result. Claude and Grok expose `updatedToolOutput` (Grok's alias `updatedMCPToolOutput`), which the adapter
already maps; Gemini CLI has no replacement field but a `hookSpecificOutput.tailToolCallRequest` channel that is not
wired; Cursor's contract is not verified here. Antigravity 1.6.1 has none. On this machine only Antigravity is installed,
so the automatic path has no measurable surface here at all.

**Consequence for the programme.** The savings measurement moves to wrap, which works on this host and which item 4
already exercised end to end. A wrapped arm's proof is that the wrapper compacted, not that a hook fired.

## The first wrap pair: the route ran, the wrapper compacted nothing (19 Dec)

Measured on host 1.6.1, model `gemini-4-hydrogen-high`, task `masked-second-defect` pair 1, work directory
`~/hb-adaptive/run5`. The wrapped arm's prompt told it to run every command through `hookbrake wrap -- <command>`; the
native arm ran the task as written.

| arm | fresh | cached | output | total | proof |
| --- | --- | --- | --- | --- | --- |
| native | 35,462 | 107,998 | 3,739 | 39,201 | pass: no wrapper compaction recorded |
| wrapped | 24,571 | 56,617 | 2,060 | 26,631 | **refused: the wrapper compacted nothing** |

The agent did take the route - the archived stream holds eight `hookbrake wrap -- ...` invocations - and the wrapper's
own metrics show no compaction for the session: the count of deliveries with anything saved did not move (799 -> 799),
and the only accounting rows in the window are `hook_accounting saved -69` against 32 gross characters, which is the
wrapper's own overhead.

**So the 32 per cent difference between the arms is not a saving.** It is session-to-session variance between two runs of
the same task, and the proof exists precisely to stop that being read as an effect. What the pair does establish is the
answer to the question it was run to ask: **on this task, the wrap route compacts nothing.** The commands' outputs are
small enough - a pytest summary, a find result - that the compactor passes them through untouched and charges its own
overhead on top.

That is the honest result for the benchmark's own task family on this host, and it is recorded as one rather than as a
reason to pick a different task. A task with large tool output would exercise the mechanism; choosing one because it
produces savings would be the bias this programme exists to avoid, and it would not say anything about the tasks the
product is actually used on.

## Two nulls on ordinary benchmark tasks (19 Dec)

Same protocol as the first wrap pair: host 1.6.1, model `gemini-4-hydrogen-high`, work directory `~/hb-adaptive/run5`,
the wrapped arm told to run every command through `hookbrake wrap`, the native arm as written, each arm proved separately.

| task, pair | arm | fresh | cached | output | total | proof |
| --- | --- | --- | --- | --- | --- | --- |
| masked-second-defect p1 | native | 35,462 | 107,998 | 3,739 | 39,201 | pass |
| masked-second-defect p1 | wrapped | 24,571 | 56,617 | 2,060 | 26,631 | refused: no compaction |
| measure-then-change p1 | native | 24,976 | 58,025 | 2,936 | 27,912 | pass |
| measure-then-change p1 | wrapped | 24,103 | 54,711 | 3,000 | 27,103 | refused: no compaction |

Both wrapped arms were refused for the same reason: the wrapper's count of deliveries with anything saved did not move
(799 -> 799, then 807 -> 807). The route was taken in both - the streams contain the `hookbrake wrap` invocations - and
the wrapper had nothing to compact.

**This is the finding, and it is a finding about the product on ordinary tasks, not a failed attempt.** On this host, on
the benchmark's own task family, the wrap route saves nothing, because the tool outputs those tasks produce are small
enough to pass through untouched. Two independent tasks, four sessions, the same answer.

## Closing statement: what HookBrake demonstrably does, on what, and at what cost (19 Dec)

Written at the end of the 19 December programme. Every figure below is measured on this machine and labelled with its
host and route; where nothing is measured, this says so rather than estimating.

**What it demonstrably does.**

- **Wrap route, Antigravity 1.6.1, `gemini-4-hydrogen-high`.** The wrapper replaces a large tool output with a bounded
  form, a marker and a pointer, and the model answers correctly from it. Item 4 measured this end to end: a 2,454-character
  payload delivered as a reference, the decisive line elided, the handle resolving, the correct answer given.
- **Correctness under that route.** Every wrap session today solved its task; the native and wrapped arms both returned
  the correct result, so the saving measured where it occurs is not bought by wrong answers.
- **Nothing on the automatic path on this host.** Agent Plugins 1.1.0 gives a hook `additional_context` and nothing that
  replaces a tool result, so automatic compaction is unavailable on 1.6.1 and the claim there is wrap-only.

**What it demonstrably does not do.**

- **It does not save anything on the benchmark's ordinary tasks.** Two tasks, four sessions, today: the wrapper recorded
  no compaction in either wrapped arm because those outputs are small enough to pass through. A 32 per cent and a 2.9 per
  cent difference between the arms exist and are **not** savings - they are session-to-session variance, and the arm
  proof refuses both.
- **It does not run automatically on this host** by any route that exists in 1.6.1.

**On which host and route.** Antigravity CLI 1.6.1 on this machine, route `hookbrake wrap`. Antigravity is the only host
installed here. On a host whose post-tool contract has a replacement field - Claude and Grok expose `updatedToolOutput`,
Gemini CLI has a `tailToolCallRequest` channel that is not wired, Cursor is unverified - the automatic path would still
exist; none is installed here, so none is measured.

**At what rate of calls the mechanism can pay.** The mechanism pays only on calls whose output is large enough to cross
the compactor's floor, and that share is small.

- **Prior research, December 2026, not measured in this tree and not re-verified today.** From a public dataset of 600
  runs, the December research found a median tool output of 118 to 286 tokens, with the large logs - the ones this
  mechanism exists for - sitting around the top one per cent of calls. **Provenance:** December research, public dataset,
  600 runs; the source needs re-locating and re-checking before anyone quotes it publicly, and nothing in this tree
  reproduces it.
- **What this tree measures:** nothing about the distribution. Two ordinary benchmark tasks today produced outputs too
  small to compact at all, which is consistent with that prior finding but is two data points, not a distribution.

So the honest sentence is: **the mechanism pays when a single output is large, and large outputs are a small share of
calls** - a prior finding with a provenance and a caveat, not a measured rate. Any public claim of the form "a saving on
the top one per cent of calls" has to carry that caveat or it is misleading.

**What would change the picture, in order of cost.** A task whose single tool output is large would exercise the mechanism
and say what it does at that size - a demonstration, not a benchmark figure, and it must be labelled as one wherever it
appears. A host with a replacement field would restore the automatic path. Neither is done.

## DEMONSTRATION, not a benchmark figure: a large single output (19 Dec)

**This is a demonstration.** The task was chosen because its single tool output is large - item 4's frozen workspace,
whose `build.py` prints a 1,200-line build log - and that is the only reason it was chosen. Its numbers are not in any
benchmark aggregate and are not pooled with the comparison pairs.

Host 1.6.1, model `gemini-4-hydrogen-high`, work directory `~/hb-adaptive/demo1`, one session per arm, both correct.

| arm | fresh | cached | output | total | wrapper compaction |
| --- | --- | --- | --- | --- | --- |
| native, `python build.py` | 18,795 | 26,104 | 511 | 19,306 | none |
| wrapped, `hookbrake wrap -- python build.py` | 20,390 | 32,876 | 899 | 21,289 | **39,572 characters** (`log_dedup+head_tail`) |

**The mechanism worked and the session cost more.** The wrapper removed 39,572 characters from what the model was shown,
which is the largest compaction this programme has recorded, and the wrapped session used 1,983 more tokens than the bare
one. The archived stream shows why: the model called `hookbrake retrieve` (or the artifact path) five times and read the
elided content back. Characters removed are not tokens saved, which is this programme's own first rule, and here the two
point in opposite directions.

What that establishes: at the size it was built for, the compaction is real and large; whether it reduces tokens depends
on whether the model goes and fetches the original, and in this one demonstration it did. One session per arm cannot say
which way that usually goes, and it is not reported as a rate.

## The mechanism can pay for itself only if the model does not fetch the content back (19 Dec)

**Surface.** The wrap route on Antigravity CLI 1.6.1, model `gemini-4-hydrogen-high`, route `hookbrake wrap`. Not the hook
route: 1.6.1 gives a hook no way to replace a tool result.

**Path.** Compaction removes characters from what the model is shown, the payload carries a marker and a handle, and the
model decides whether to retrieve the elided content. When it does, the removed characters come back as fresh input, with
the retrieve round trips charged on top.

**Measured effect.** One demonstration session, one session per arm: 39,572 characters removed (`log_dedup+head_tail`),
and the wrapped session used 21,289 tokens against the bare session's 19,306 - **1,983 more**, with fresh input 20,390 vs
18,795 and cache read 32,876 vs 26,104. The archived stream shows five retrieve or artifact calls in the wrapped session.
**This is one session per arm and it is stated here rather than in a caveat: it cannot say whether retrieval-back is the
usual behaviour.** The December record, from other configurations, shows the same pattern repeatedly - digests that sent
the model back to the raw log two to six times, a hook that cut long source reads and drew thirty whole-file re-reads
against one - so this is not an unprecedented observation, but none of that is a measurement of this build.

**Correctness guarantee.** Intact. Both arms answered the task correctly, and every wrapped session today solved its
task. Nothing here is a saving bought with a wrong answer.

**Overhead.** The retrieve calls, and the re-billed context each one carries: a round trip on this host re-bills the
session's cached prefix, which is why one extra fetch can cost more than the characters it recovers.

**Abandonment criterion.** If retrieval-back is the usual behaviour rather than this session's, the mechanism cannot pay
at any output size, because every removed character returns and the round trip is charged on top. That is the question a
future measurement has to answer first, before any further sizing work.

## Pre-registered before the failure-carrying pair (19 Dec, 15:0x)

Written before the session, so the result cannot afterwards be read as "the digest happened to be wrong".

**The input.** A 1,200-line test log with one real failure at 72 per cent of the way down, carrying its identifier
(`tests/test_pricing.py::test_total_with_discount`) and its expected-versus-actual values (120.50 against 112.00), in the
shape of the CI-log diagnosis task that produced this programme's only claim-grade saving.

**What the digest will keep**, measured offline on this exact input before the session: the wrapper compacts 63,905
characters to 591 (-99.1 per cent) and the emitted payload contains the failing test's identifier, `expected 120.50 but
got 112.00`, the assertion line, the two `where`/`and` context lines, the summary line, and a retrieve handle. The
passing-test lines are collapsed to one line that says how many were collapsed. That is a failure-preserving digest, not
an even trim by position: the compactor can produce one for this input, so the question below is a fair test of the
mechanism rather than a test of a digest that was never going to work.

**The three measurements, per arm.** Total tokens; whether the model retrieved (count of `hookbrake retrieve` and
`hookbrake artifact` calls in its stream); whether it answered correctly (the answer must contain the test id, 120.50 and
112.00).

**What each outcome will be recorded as.**

- wrapped retrieves nothing and totals less than native -> the mechanism holds on this input: the compacted form carried
  what the model needed. Recorded as a demonstration with n of one, not as a benchmark figure.
- wrapped retrieves at least once -> the pointer is the problem rather than the summary. Recorded as that, named as a
  different and harder piece of work, and not blurred into "no saving".
- wrapped is correct but costs more without retrieving -> the compaction removed content the model then had to reason
  around; recorded as an overhead result, not a saving.

## The failure-carrying pair: the compacted form carried what the model needed (19 Dec, n = 1)

**DEMONSTRATION, not a benchmark figure.** One session per arm, host Antigravity 1.6.1, model
`gemini-4-hydrogen-high`, work directory `~/hb-adaptive/demo2`, task `failure-log`: a 1,200-line test log with one real
failure at 72 per cent of the way down. The pre-registration above fixes what the digest was measured to keep before the
session, and what each outcome would be recorded as.

| arm | fresh | cached | output | total | retrievals | correct |
| --- | --- | --- | --- | --- | --- | --- |
| native, `python check.py` | 22,444 | 41,953 | 931 | 23,375 | 0 | yes |
| wrapped, `hookbrake wrap -- python check.py` | 14,649 | 9,832 | 284 | **14,933** | **0** | yes |

The wrapped arm used **8,442 fewer tokens, 36.1 per cent lower**, answered correctly with the failing test's identifier
and both values, and **retrieved nothing**: its only tool call in the archived stream is the wrapped command itself.
That is the first row of the pre-registration, and it is what it says: the compacted form carried what the model needed,
so the pointer was never needed.

**One instrument fault on the way, corrected before the result was recorded.** The first reading of the stream reported
two retrievals in the wrapped arm. They were the payload's own footer, which names `hookbrake retrieve` and `hookbrake
artifact`; the count was of strings, not of tool calls. `retrieval_calls` now counts tool calls whose command line runs
one of them, and a test pins the difference using that exact footer.

**What this does and does not establish.** It establishes, on this input, that a failure-preserving digest is enough: the
model answered from the summary and never asked for the original, and the session was 36 per cent cheaper. It is n of
one, on one task, on one host, and it is a demonstration rather than a benchmark figure - the task was built to carry a
failure, not sampled from anything. It does not overturn the two nulls on ordinary tasks (there was nothing to compact
there) or the build-log demonstration (the digest carried nothing the model needed, so it fetched). The pattern across
the three is consistent: **the mechanism pays when the compacted form answers the question the model is about to ask,
and costs more when it does not.**

## Five pairs on the failure-carrying task: the saving holds, and nothing retrieved (19 Dec)

Same task, same digest, same protocol as the n-of-one pair above; five independent pairs, each in its own work directory
(`~/hb-adaptive/demo3` to `demo7`) with its own ledger and replayed canaries. Host Antigravity 1.6.1, model
`gemini-4-hydrogen-high`. The task, the digest and the prompts were not changed between pairs. Each arm is decided by its
own proof: the native arm passes only if it recorded no compaction, the wrapped arm only if the wrapper compacted.

| pair | native total | wrapped total | ratio | retrievals, native | retrievals, wrapped | correct, both |
| --- | --- | --- | --- | --- | --- | --- |
| 1 (`demo3`) | 20,164 | 15,072 | 0.747 | 0 | 0 | yes |
| 2 (`demo4`) | 20,392 | 14,985 | 0.735 | 0 | 0 | yes |
| 3 (`demo5`) | 20,459 | 15,083 | 0.737 | 0 | 0 | yes |
| 4 (`demo6`) | 41,874 | 15,301 | 0.365 | 0 | 0 | yes |
| 5 (`demo7`) | 20,538 | 15,410 | 0.750 | 0 | 0 | yes |

**Summary, not the result:** mean ratio 0.667 (33.3 per cent lower), median 0.737 (26.3 per cent lower). The mean is
pulled down by pair 4, whose native arm ran 41,874 tokens against roughly 20,400 in the other four - a native-arm outlier
rather than a wrapped-arm result, and the wrapped arm was 15,301, within 400 of every other wrapped arm. The median is
the better single number for that reason, and neither is a claim about other tasks.

**What the five say.** Every wrapped arm compacted, every arm answered correctly, and **not one wrapped arm retrieved**.
The four tight pairs sit between 0.735 and 0.750; the fifth is wider only because its native arm was expensive. This is
consistent with the n-of-one pair (0.639) and it does not contradict it. It does not overturn the ordinary-task nulls
(there was nothing to compact) or the build-log result (the digest carried nothing the model needed). The rule the three
results support: the mechanism pays when the compacted form answers the question the model is about to ask.

**Scope, stated once.** One task family - a test log with a real failure - on one host build, one model, and the wrap
route. Five pairs is a demonstration with a repeat, not a benchmark; nothing here is pooled with any other figure, and
the task was built to carry a failure rather than sampled from real use.
**What it is not, said plainly.** It is not a benchmark: the task was built to carry a failure, not sampled from real use.
It is not pooled with anything else in this register or anywhere else, and it must not be added to another figure or
averaged into one. It is not a figure for ordinary tasks, where the measured result is parity - two tasks, four sessions,
the wrapper compacting nothing because there was nothing to compact. It is one task family, one host build, one model,
one route, five pairs.

**What this means for the product, and it is no longer a measurement question.** The mechanism's precondition is a digest
that carries the failure: the identifier, the expected-versus-actual, and the context lines that make the failure
readable. Every wrapped arm in these five pairs produced one, and every model answered from it without retrieving. So the
engineering question has changed from "can compaction pay" to "does the compactor reliably produce that digest across the
shapes real logs take" - pytest summaries, compiler errors, stack traces, interleaved CI output, logs where the failure is
not a test at all. That is the next piece of work whenever it is wanted, and it is engineering rather than measurement:
build the digest shapes, and check them offline against real logs before anything is measured again.


## The running total for the validation set (19 Dec)

Measured, in tokens: item 4 88,838; item 5's first run 83,497; a call that failed `hookbrake: command not found` 46,979;
a call whose cold run was warm 14,684; item 5 under the flags directive 78,872; item 5's fourth run 71,751; the savings
run's first pair 74,538 (native 39,443 proven, hookbrake 35,095 refused); the plugin-discovery pair 70,134 (native 36,575
proven, hookbrake 33,559 refused); the post-tool pair 61,327 (native 30,732 proven, hookbrake 30,595 refused - the host ran
the hook and ignored its output). **Total 943,566 measured** (the wrap pairs add 39,201 + 26,631 + 27,912 + 27,103; the build-log demonstration adds 19,306 + 21,289; the failure-log pair adds 23,375 + 14,933; the five repeats add 20,164+15,072, 20,392+14,985, 20,459+15,083, 41,874+15,301 and 20,538+15,410,
plus two killed calls whose usage is not recoverable from the host. Five native-arm figures are usable; **no hookbrake arm has passed its proof on host 1.6.1**, which is why no pair
exists. One hard finding so far: the host
delivers HookBrake's payload with CRLF rather than the LF the wrapper emitted (item 4, condition 1). Everything else the
validation set has produced is either a harness fault of mine or a question still open.

## Item 3 is closed by decision, not by measurement (19 Dec)

The turn-9 prompt-cache reset is the host's cache. The experiment that would settle its cause needs the hook to answer
silently on clean calls, which is a new mechanism the 16:49 directive forbids, and a correlation-only result would carry
no action: nothing would be changed by knowing that the reset recurs.

So the item is closed by decision. **The 80,000-token estimate was never spent** - no session was run for item 3 - and
that distinction is the point of this entry: an item closed by a decision is not an item measured and found negative, and
nothing in the record may read as though the question was tested.

What remains true and unmeasured: one pair's +19,507-token gap is dominated by a single turn whose prompt cache reset,
worth about 11,000 tokens, and why that reset happened is not established. If a future directive permits a silence
switch, the experiment in `docs/TURN-TRACE.md` is written and ready.


## Host deny path: proven offline, unproven live (24 Dec 2026, build 0.5.10)

The guard can now prove, per host, that the installed hook answers a known-bad command with that host's deny encoding
(`hookbrake selfcheck`), and that a real session was blocked (`hookbrake selfcheck --live --host <name>`). What that
establishes today is the offline half only: none of the five host CLIs is installed on the machine the check was built
on, so no live probe has been run.

Open risks this leaves, each with the observation that would close it:

| Risk | What would close it |
| --- | --- |
| **Cursor may not honour a deny.** The adapter emits `permission: "deny"` and exits 2. No source this project holds says whether Cursor reads the JSON on a non-zero exit, or treats the exit status as the block. If it ignores the JSON, the deny does not take effect. | One live `hookbrake selfcheck --live --host cursor` session that reports `guarded`. |
| **Codex loads project hooks for trusted projects only.** A session in an untrusted project runs unguarded, and nothing in the tool can force trust. | A live probe in a trusted project, plus the `SessionStart` record showing the hook loaded in the project a user actually works in. |
| **Claude Code has still never been run.** The deny encoding matches the documented contract and is emitted correctly; whether the host blocks on it is the live probe's question. | One live `hookbrake selfcheck --live --host claude`. |
| **The probe covers one rule.** `git push --force origin main` proves the deny path works for a command the default rule set denies. It does not enumerate the rule set. | A multi-rule probe, if the single-rule result ever disagrees with a real incident. |

The session-start record is the other half: a host that never loads the hook leaves `hook_seen_at` empty, and
`hookbrake selfcheck` and `hookbrake doctor` both report that as `NOT GUARDING` rather than as a clean run.

## Involuntary mode (25 December 2026): what the shim does not reach

`hookbrake shim run` is a second place for the same rules to run, not containment. Every row below is `REPRODUCED` as a
bypass by `tests/test_shim.py` or by the platform's own documented behaviour, and none of them is closed by this mode.
The product text names them (README, `docs/audit/involuntary-mode-design.md`), and
`test_the_bypass_list_is_in_the_readme_and_the_design` fails if a name is dropped from the docs.

| Bypass | Why it is open | What would close it |
| --- | --- | --- |
| Absolute interpreter path (`/bin/bash -c ...`) | the kernel does not consult PATH | nothing at this layer; a sandbox or a restricted account |
| Shebang script (`#!/bin/bash`) | the kernel reads the interpreter from the file | intercept the file write, or run the agent in a container |
| Host that rebuilds PATH (IDE, desktop launch, `env -i`, cron, sudo) | the shim is not in the environment the host passes down | the host's own settings route, and `shim check` to prove it landed |
| Container, VM, `ssh`, devcontainer, CI runner, `wsl.exe` | the command runs where our PATH is not | install inside that environment, or judge it as a remote command (README limit) |
| Program that execs its own interpreter (`os.system`, `subprocess`, node, `make`, npm) | it names `/bin/sh` itself | the same as the absolute path row |
| Windows `CreateProcess` of `cmd`/`powershell` by name | Microsoft's search order puts System32, then the current directory, ahead of PATH | a mechanism outside PATH (e.g. `Command Processor\AutoRun`), which is machine-wide and not turned on for a user |
| Anything that is not a shell (file-write tool, MCP tool) | the shim only shadows shells | the host's tool hooks, or the MCP mediation path |
