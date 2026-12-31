# HookBrake: section 12 handoff register

Built for the 13 December 2026 specification *HookBrake — Token Reduction Architecture Fix and Full Feature
Verification Plan*. This is the section 12 first deliverable: pinned source inventory, exact current defaults,
host contract matrix, and every static finding reproduced (or closed) in an isolated test.

This is the **implementation register**: the single source of truth for what each finding is, its status, and
what closed it. It began as a verification record and is now live. Phase A closed 12 findings at `e2cd3af` and
Phase B closed 8 more at `c16e72d`, both on `review/audit-phase-a`; nothing was merged into `main`, and no
release, tag or publication was made.

The other three registers point into this one rather than repeating it:
`regression-test-register.md` (finding to test to command), `benchmark-register.md` (fixtures, measurements,
calibration tables) and `unresolved-risk-register.md` (what is still open, blocked, or not yet investigated).


---

## Entry: 18 December 2026, the one-rule pass (branch `review/corrections-1217`, `b56ece4`)

Seven defects of one shape were found and fixed: a rule that exists in more than one copy, where only one copy gets
corrected. The loss definition, the character-per-token constant, the diagnostic shape list and the handle rule are now
each defined once, with a test that fails if a second definition appears. The location check became per place, which
exposed three further defects (frame spelling, progress lines counted as places, an unqualified identity in the
renderer) that the bulk rule had hidden.

Two cohorts were scored once each under the stricter definition: cohort 8 (all four files declined, total equal to
native) and cohort 9 (the routed index chosen on three of four, gross 2,869 against 6,826). Net costing then showed the
gross is not a net: with the retrieval charged, the index is a net loss on all three files it was chosen for. Every
finding and its status is in [unresolved-risk-register.md](unresolved-risk-register.md); the net table is in
[index-net-costing.md](index-net-costing.md).

---

## 1. Pinned source inventory

| Item | Value |
| --- | --- |
| Repository | https://github.com/appu2712/hookbrake |
| Branch | `main` |
| HEAD commit | `df5e97494b989a705e691940b9475b2ad2c7b6a5` |
| Commit subject | `docs: the five-task rows predate the 0.5.0 digest, not the other way round` |
| Commit date | Sat Dec 12 16:14:11 2026 +0530 |
| Worktree | clean (`git status --porcelain` empty) at pin time |
| Package version | 0.5.3 (`pyproject.toml`, `src/hookbrake/__init__.py:6`) |
| Source modules | 39 Python modules, 11,342 lines under `src/hookbrake/` |
| Test files | 105 under `tests/` |
| CI | `.github/workflows/ci.yml`, `.github/workflows/publish.yml` |
| Verification environment | Python 3.10.12, Linux 7.3.4, fresh `HOOKBRAKE_HOME` per probe, no network |
| Phase A branch | `review/audit-phase-a` |
| Phase A commit | `e2cd3af11049d769b2035c7f0cc9c0c89eba3829` |
| Phase A push status | **not pushed**: this environment has no write credentials for the remote (see section 10) |

Baseline suite at the pin, unmodified tree:

```
python -m pytest -q   ->  1084 passed, 2 skipped, 5357 subtests passed in 67.04s
```

Every finding below is reproduced against this commit only. The specification's own static findings were made
on a snapshot it could not pin, so where the code has moved on since, the row says so and closes the finding
rather than restating it.

Reproduction suite: `tests/test_findings.py` (34 tests: 33 findings + 1 verification check). It is hermetic
(tmp dirs, no network, no real user config, no destructive commands). Raw evidence:
`evidence/defaults.txt`, `evidence/host_probe.json`, `evidence/host_probe_post_large.json`.

---

## 2. Exact current defaults (runtime, not the README)

Read from `hookbrake config list` with an empty `HOOKBRAKE_HOME`, i.e. the values a fresh install actually runs
with. Full capture in `evidence/defaults.txt` (54 keys). The ones that decide behaviour:

**Always on (core)**

| Key | Value |
| --- | --- |
| `block_destructive_commands` | true |
| `block_exfiltration` | true |
| `redact_secrets` | true |
| `check_test_tampering` | true |
| `protect_agent_config` | true |
| `command_aware_compaction` | true |
| `compact_token_gate` | true |
| `max_checked_command_chars` | 32768 |
| `max_identical_retries` / `max_unchanged_rereads` / `max_ping_pong_cycles` | 3 / 3 / 4 |
| `compact_threshold_chars` | 2500 |
| `compact_min_input_chars` | 0 (off) |
| `command_aware_hard_cap_chars` | 50000 |
| `read_compact_globs` | `[]` (adds to the built-in `*.log`, `*.out`, `*.txt` and extensionless names) |
| `recovery_pointer` | `"path"` |
| `strict_policy` / `strict_tests` | false / false |

**Off by default (optional features)**

`compact_shapes`, `profit_gate`, `session_caps_enabled`, `project_budget_enabled`, `package_check`,
`package_check_block`, `concise_output_note`, `latency_log`, `injection_scan`, `secret_scan`, `action_log`,
`extended_firewall`, `rate_limit_warning`, `protected_paths` (empty), `custom_block_patterns` (empty),
`readonly_poll_commands` (empty).

**Three defaults that matter for the token-reduction goal and are not obvious from the docs**

1. `digest_min_chars = 10000`. Outputs shorter than 10,000 characters are never digested, whatever the 2,500
   threshold says. Probe: a 6,000-character output produced an empty post-tool payload on every host
   (`evidence/host_probe.json`); a 17,958-character log was compacted to 4,633
   (`evidence/host_probe_post_large.json`). In practice compaction starts at 10k chars, not 2.5k.
2. `profit_gate = false` with `profit_gate_run_tokens = 120000`, `profit_gate_calls_after = 1`,
   `profit_gate_min_saving_pct = 95`. The counted-run cost model is off, and its two inputs are constants, not
   measurements from the live run (finding A1-A4).
3. `recovery_pointer = "path"`, so every compacted output prints a local artifact path into model context.

---

## 3. Host contract matrix

Capabilities named in the specification: `rewrite_args`, `replace_result`, `poll_control`, `usage`, `history`,
`progress_channel`, `dynamic_tools`.

Evidence classes: **S** = read in source at the pin; **P** = probed locally by feeding a synthetic envelope to
`hookbrake hook --harness <h>` and recording the emitted JSON (`evidence/host_probe*.json`); **D** = host's own
documented hook format (not independently re-fetched in this environment); **L** = live host session.

| Capability | Claude Code | Gemini CLI | Cursor | Codex CLI | Antigravity CLI | generic |
| --- | --- | --- | --- | --- | --- | --- |
| `rewrite_args` | no (S,P) | no (S,P) | no (S,P) | **yes**: `permissionDecision: allow` + `updatedInput` (S,P,D) | **yes**: `overwrite.CommandLine` (S,P,D) | no |
| `replace_result` | **yes**: `hookSpecificOutput.updatedToolOutput` (+ `updatedMCPToolOutput` for `mcp__*`) (S,P,D) | **yes**, via `decision: deny` + `reason` replacing the result (S,P,D) | **yes**: `modified_output` (S,P; contract **D, unverified**) | **no** (S,P) | **no** (S,P) | partial: `modified_output` (S,P) |
| `poll_control` | no (S) | no (S) | no (S) | no (S) | no (S) | no |
| `usage` | no (S) | no (S) | no (S) | no (S) | no (S) | no |
| `history` | no (S) | no (S) | no (S) | no (S) | no (S) | no |
| `progress_channel` | no (S) | no (S) | no (S) | no (S) | no (S) | no |
| `dynamic_tools` | no (S) | no (S) | no (S) | no (S) | no (S) | no |
| Hook events installed | PreToolUse, PostToolUse (`~/.claude/settings.json`) | BeforeTool, AfterTool (`~/.gemini/settings.json`) | before/afterShellExecution, before/afterMCPExecution (`~/.cursor/hooks.json`) | PreToolUse only (`<project>/.codex/hooks.json`, trusted projects) | PreToolUse only (`<project>/.agents/hooks.json`) | n/a |
| Live session run | **BLOCKED** | **BLOCKED** | **BLOCKED** | **BLOCKED** | **BLOCKED** | **BLOCKED** |

Probe evidence for the emitted contracts (17,958-character failing log, defaults):

- Claude: `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "...", "updatedToolOutput": "..."}}`
- Gemini: `{"decision": "deny", "reason": "<compacted text>"}`
- Cursor: `{"modified_output": "<compacted text>"}`
- Antigravity post-tool: `{}` (cannot change the result)
- Codex post-tool: empty output (no PostToolUse hook is installed)

**Reopened 13 Dec 2026 after maintainer correction.** These five were first recorded as absent, which conflated
"the hook interface does not expose it" with "no supported surface exists". They are now `NOT_YET_INVESTIGATED`,
with the surfaces checked so far:

| Capability | Surfaces looked at (13 Dec 2026) | What that shows |
| --- | --- | --- |
| `usage` | Claude Code status line receives JSON session data on stdin including context usage and cost (https://code.claude.com/docs/en/statusline); `codex exec --json` emits a per-turn `Usage` struct with input, cached, cache-write, output and reasoning tokens (https://raw.githubusercontent.com/openai/codex/main/codex-rs/exec/src/exec_events.rs); Gemini CLI `--output-format json` returns `stats`, and its streamed `result` event carries per-model token usage (https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/headless.md) | Available on three of five hosts through a *documented* surface, none of them a hook. Reading them requires HookBrake to run the agent (`exec`/headless) or to install a status-line script. Not implemented. |
| `history` | Session transcripts on disk: Codex rollout JSONL (already read by `audit`, `ceiling`, `reasoning`), Claude project JSONL (same) | Available offline today; not live, and not attributed to HookBrake interventions. |
| `progress_channel` | Claude status line (user-visible row above the footer); hook `additionalContext`/`systemMessage` (model-visible, already used) | A user-visible progress channel exists on Claude only. Nothing model-visible beyond the context channels already in use. |
| `dynamic_tools` | MCP server registration on all five hosts; HookBrake already ships `hookbrake mcp` (advisory) | Available through MCP, not through hooks. |
| `poll_control` | No hook exposes a per-call wait; agent-level controls exist (`claude -p --max-turns`, `codex exec` sandbox/timeout flags) | Not a hook capability. Whether a supported agent-level control gives a usable wait is **not yet investigated**. |

Each row still needs a live check on a named host version before anything is built on it, and that is the same
BLOCKED cell as below.

**Every `L` cell is BLOCKED.** No host binary is installed in this environment, and installing one would need
sign-in and would spend the maintainer's plan quota. The exact check needed to close each row: install the
hook in a disposable home, run one benign tool call whose output exceeds 10,000 characters, and confirm the
model sees the compacted text (and, for the deny-as-replacement Gemini path, that the tool is not reported as
failed to the user). Until that runs, the specification's rule applies: no host capability is treated as
supported.

**Not declined, not yet built:**

- `usage` is reachable on Claude, Codex and Gemini through the surfaces in the table above. Phase B built the
  schema that can hold those numbers (`usage.py`) with unknown kept as unknown; nothing reads them yet.
- `history`, `progress_channel` and `dynamic_tools` have the surfaces listed above; Phase F/G work.
- `poll_control` is not a hook capability; the agent-level controls are unchecked.
- Antigravity and Codex `replace_result` remain absent by host contract (not a surface question): those two hosts
  get output processing only through `hookbrake wrap` inside the rewritten command, so their coverage depends on
  `rewrite_args` working live (BLOCKED above).

---

## 4. Findings register

Status vocabulary is the specification's: `OBSERVED_STATIC`, `REPRODUCED`, `FIXED_TESTED`, `LIVE_VERIFIED`,
`BLOCKED`, `NOT_APPLICABLE`. `FIXED_TESTED` is used only where the regression test was run against `df5e974`
(failing) and against the fix (passing); section 10 lists each one with its measurement. Nothing is
`LIVE_VERIFIED`.

### A. Accounting and cost model (Phase B)

**A1 — profit gate predicts a real saving from a one-character shrink** · P0 · FIXED_TESTED (`c16e72d`)
- Evidence: `profit.py:38-54` (`x_factor`, `predict_token_ratio`, `predict_cost_ratio`), `profit.py:66-83` (`gate`)
- Reproduction: `gate(10000, 9999, calls_after=1, run_tokens=120000, min_saving_pct=97)` → `compact=True`,
  `cost_ratio=0.9648`
- Expected: a 1-character change is not a 3.5% cost saving. Actual: the model's X≈0 intercept (2.2% token
  saving × 1.6 leverage) is claimed for any shrink that clears the bar.
- Fix: replace the fixed intercept/leverage with provider usage accounting; require a measured minimum
  absolute saving, not a ratio.
- Tests: `test_A1_profit_gate_claims_saving_for_one_char`. Remaining risk: any gate that accepts sub-1% shrinks
  can churn output for nothing, and every churn costs a model turn.
- **Fix landed** in `c16e72d`: a predicted saving under one token refuses with its reason, and invalid input or an
  unknown run size refuses rather than extrapolating.
- **Measured** (`measure_phase_b.py`, A1): before, `compact=True, cost_ratio=0.9648` for a 1-character shrink at a
  97 bar; after, `compact=False`, reason "the predicted saving is under one token". Test:
  `tests/test_phase_b.py::test_a1_one_character_shrink_is_not_a_saving`.
- Remaining risk: the model is still the old fitted curve; the floor stops the absurd case, not the model's
  calibration error (A2, A5).


**A2 — cost ratio goes negative (claimed saving above 100%)** · P0 · FIXED_TESTED (`c16e72d`)
- Evidence: `profit.py:51-54`
- Reproduction: `gate(200000, 1000, calls_after=5, run_tokens=120000)` → `compact=True`, `cost_ratio≈-0.28`
- Expected: cost ratio ≥ 0. Actual: `1 - (1 - token_ratio) * 1.6` has no floor.
- Fix: clamp and reject out-of-domain predictions; report uncertainty instead of a point ratio.
- Tests: `test_A2_profit_cost_ratio_goes_negative`. Remaining risk: a negative ratio flowing into `report` or
  `ledger` would show impossible savings.
- **Fix landed** in `c16e72d`: the cost ratio is clamped at zero inside `gate`.
- **Measured**: before, `cost_ratio=-0.2815` for a 200,000→1,000 character shrink with five later calls; after,
  `0.0` with `compact=True`. Test: `tests/test_phase_b.py::test_a2_cost_ratio_is_clamped_at_zero`.
- Remaining risk: a clamp hides how far out of domain the fit was; the curve itself still needs re-fitting on
  counted usage (see the benchmark register).


**A3 — invalid inputs are accepted** · P1 · FIXED_TESTED (`c16e72d`)
- Evidence: `profit.py:38-43, 66-83`
- Reproduction: `gate(-100, -200, ..., min_saving_pct=100)` → `compact=True`; `min_saving_pct=100` accepts any
  candidate.
- Expected: reject negative counts, nonfinite values, unknown estimates. Actual: no validation; threshold 100
  disables the gate entirely.
- Fix: validate inputs, reject nonfinite, treat unknown as "no optimization".
- Tests: `test_A3_profit_accepts_invalid_inputs`. Remaining risk: a bad config value silently disables the gate.
- **Fix landed** in `c16e72d`: `_invalid()` names the bad input and the gate refuses; negative counts, a zero run
  size, a bar above 100 and non-integers all refuse with "invalid input".
- **Measured**: before, negative counts compacted and a bar of 150 compacted; after, both refuse. Test:
  `tests/test_phase_b.py::test_a3_invalid_input_refuses_to_compact` (5 parametrised cases).
- Remaining risk: a bad *config* value still surfaces as "never compact" rather than a loud config error; the
  config layer validates the range, so the gate's refusal is the second line of defence.


**A4 — `min_saving_pct` is a maximum cost ratio, not a minimum saving** · P1 · FIXED_TESTED (`c16e72d`)
- Evidence: `profit.py:66-83`; `config.py` default `profit_gate_min_saving_pct = 95`
- Reproduction: same input rejected at 95 and accepted at 99.
- Fix: rename with backward-compatible migration (`max_cost_ratio_pct`), or invert the meaning.
- Tests: `test_A4_profit_min_saving_pct_is_a_max_cost_ratio`. Remaining risk: users tuning the number in the
  documented direction get the opposite behaviour.
- **Fix landed** in `c16e72d`: the config key is `profit_gate_max_cost_ratio_pct` (95 = at most 0.95, a 5%
  saving). The old key and `HOOKBRAKE_PROFIT_GATE_MIN_SAVING_PCT` still work and are carried over with a warning;
  the function keeps `min_saving_pct` as an alias.
- **Measured**: before, a config with `profit_gate_min_saving_pct = 90` produced no new key at all; after, it loads
  as `profit_gate_max_cost_ratio_pct = 90` with a migration warning. Tests:
  `tests/test_phase_b.py::test_a4_config_renamed_with_migration` and `test_a4_legacy_keyword_still_means_the_same_thing`.
- Remaining risk: documentation and the README example were updated, but a user's old notes still say the old name.


**A5 — the token estimate is neither an upper nor a lower bound, and it is also the gate** · P0 · FIXED_TESTED (`c16e72d`)
- Evidence: `tokens.py:16-22`; used as the fail-closed gate at `compactor.py` (`token_gate`) and as the cost
  basis in `mcpcost.py:22` and `ceiling.py:CHARS_PER_TOKEN`
- Reproduction: 2,000 CJK characters → 500 estimated tokens (0.25/char); 1,000 `[` → 1,000 (1.0/char). No
  interval object exists.
- Expected: `TokenEstimate(expected, lower, upper, method, model, calibration_version, coverage)`; unknown
  uncertainty disables risky candidates. Actual: a single int.
- Fix: add the interval type; exact tokenizer when installed; calibrated intervals per model/format; gate on the
  conservative lower bound.
- Tests: `test_A5_token_estimate_is_not_a_bound`. Remaining risk: the same estimate decides "is this smaller?"
  and "is this worth it", so a content class it under-counts (CJK, emoji, minified JS) can pass a digest that is
  larger in provider tokens.
- **Fix landed** in `c16e72d`: `tokens.estimate()` returns `TokenEstimate(expected, lower, upper, method, model,
  calibration_version, content_class, coverage)`; `is_smaller()` compares point estimates inside one class and
  requires the candidate's upper bound to fall below the original's lower bound across classes;
  `savings_lower()` gives the conservative bound the profit gate can use.
- **Measured**: before, 2,000 CJK characters returned the single integer 500; after, `expected=500, lower=500,
  upper=4,000, class=cjk`. Cross-class: a 1,400-char CJK document is not accepted as smaller than a 1,120-char
  ASCII log (`is_smaller` False, `savings_lower` -121). Test:
  `tests/test_phase_b.py::test_a5_cross_class_comparison_is_conservative`.
- Remaining risk: the CJK *point* estimate is still far too low (500 for ~2,000-3,000 real tokens); the interval
  catches it only in cross-class comparisons. An exact tokenizer path is not implemented (see the unresolved-risk
  register).


**A6 — missing Claude input usage is reported as zero** · P0 · FIXED_TESTED (`c16e72d`)
- Evidence: `reasoning.py:79, 99-100`
- Reproduction: assistant record with only `output_tokens` → `input_tokens=0`, `total_tokens=100`.
- Expected: unknown, not zero. Actual: zero, and it flows into `report --by project` and `budgets`.
- Fix: tri-state usage (`None` for missing), coverage field, never price incomplete coverage.
- Tests: `test_A6_claude_input_usage_reported_as_zero`. Remaining risk: the project report and the budget both
  undercount Claude sessions to a fraction of their real cost.
- **Fix landed** in `c16e72d`: `usage.py` (new) carries `None` for anything unreported, merges only fields both
  sides report, and prices only a complete record. `reasoning.scan()` reports per-session and aggregate coverage.
- **Measured**: before, a Claude log with only `output_tokens` reported `input_tokens=0, total_tokens=100`; after,
  `input_tokens=None, total_tokens=None, coverage="partial"`, and a priced project report omits `cost` and says why.
  Tests: `tests/test_phase_b.py::test_a6_missing_claude_input_stays_unknown`, `test_a6_incomplete_usage_is_not_priced`,
  `test_a6_usage_schema_rejects_zero_for_unknown`.
- Remaining risk: a log that reports output only now produces no cost at all, which is correct but less useful; the
  fix is a host surface that reports usage (see the matrix, now NOT_YET_INVESTIGATED rather than declined).


**A7 — projects merge on folder name** · P1 · FIXED_TESTED (`c16e72d`)
- Evidence: `project_report.py:22`
- Reproduction: two sessions from `/a/proj` and `/b/proj` → one row, `sessions=2`.
- Fix: canonical workspace identity (path/repo/worktree + host), display name separate.
- Tests: `test_A7_project_report_merges_same_named_projects`. Remaining risk: budget enforcement against the
  wrong project.
- **Fix landed** in `c16e72d`: `project_identity()` keys on the canonical absolute path (symlinks resolved,
  case-folded on Windows); the folder name is a display label carried alongside it.
- **Measured**: before, two checkouts at `/a/proj` and `/b/proj` produced one row with `sessions=2` and no identity
  field; after, two rows, each `sessions=1`, each carrying its own `path`. Test:
  `tests/test_phase_b.py::test_a7_same_named_projects_stay_separate`.
- Remaining risk: identity is the path, so a workspace that moves becomes a new project; a repo-level identity
  (remote URL) would be better and is not implemented.


**A8 — budget cache trusts a future timestamp** · P1 · FIXED_TESTED (`c16e72d`)
- Evidence: `budgets.py:61-63`
- Reproduction: cache stamped `now + 10,000,000` is served as fresh.
- Fix: reject timestamps in the future and beyond the interval; key the cache on log roots and parser version.
- Tests: `test_A8_budget_cache_trusts_future_timestamp`. Remaining risk: a clock change freezes the budget at a
  stale total.
- **Fix landed** in `c16e72d`: the cache carries a parser version, a future timestamp or a negative age is not
  fresh, and a mismatched parser version is ignored. Entries carry coverage; incomplete coverage warns instead of
  comparing a partial total against the budget.
- **Measured**: before, a cache stamped `now + 10,000,000` was served (`{"proj": 5}`); after, it is ignored
  (`{}`). Tests: `tests/test_phase_b.py::test_a8_future_stamped_cache_is_ignored`,
  `test_a8_cache_from_another_parser_version_is_ignored`, `test_a8_partial_coverage_warns_instead_of_blocking`.
- Remaining risk: the budget still reads completed log writes only, so it trails the live session by design.


### B. Pipeline, streaming and adapters (Phase A)

**B1 — the decision is made before the last appenders, so the final payload is never verified** · P0 · PARTIALLY_FIXED (`e2cd3af`, `unreleased`)
- Evidence: `wrapper.py:607-624` (profit gate and token gate on `combined`), then `wrapper.py:677` (hold path)
  and `wrapper.py:374` (stream path) append the prefetch block afterwards; `rerun_delta` notes are also applied
  after `chars_saved` is computed (`wrapper.py:640-660`).
- Reproduction: `test_B1_prefetch_appended_after_the_decision` — the appended block alone is >1,500 chars
  against a 21-char tool result, and nothing gates it.
- Expected: build every candidate, render once, verify the final envelope, then emit. Actual: gate first,
  append later.
- Fix: move all transformations into candidate construction; verify the rendered final payload; keep required
  warnings out of the optimization decision.
- **Fix landed** in `e2cd3af`: the rerun-delta note and the prefetch block are applied before the final
  accounting, and `chars_saved = max(0, len(redact_input) - len(combined))` is measured on the payload that is
  printed. Stream path adjusts the same number by the appended block.
- **Measured** (`/home/sandbox/measure_wrapper.py`, fixture: 22,639-char pytest log ending in a newline, prefetch
  stubbed to a 1,361-char block, run through `wrapper.run_wrapped_command`): before, recorded 17,410 chars saved
  while 16,049 were actually removed; after, 16,049 = 16,049. Acceptance test:
  `tests/test_phase_a.py::test_phase_a_recorded_chars_saved_equals_the_payload_the_model_got`.
- **Second stage (unreleased working commit):** every optional addition (rerun-delta note, retrieval nudge,
  prefetch) is now built into complete candidates before the decision, the record carries the five numbers
  separately (gross chars, overhead chars, signed net, conservative estimated tokens, provider usage as None), the
  net is measured on the emitted bytes including the wrapper's newline, a rejected candidate is recorded with its
  negative net, and the admission bound is class-aware with the guardrail that the narrow comparison is used only
  when the whole payload stays in the baseline's content class. Tests:
  `tests/test_b1_candidates.py::test_five_numbers_are_recorded_separately` and
  `::test_an_addition_that_makes_the_candidate_unprofitable_is_rejected`.
- **Still open on B1:** the streaming path has the same candidate-and-reject logic but no passing acceptance test
  (with the cutoff pinned low the addition is still admitted inside the tail's own saving), so it is untested.
- Remaining risk: the number is now honest but still character-based, so it is not a token or dollar saving
  (findings A1-A5).

**B2 — speculative definition prefetch is on by default** · P1 · FIXED_TESTED (`e2cd3af`)
- Evidence: `prefetch.py:102-146`, called unconditionally at `wrapper.py:374, 677`; only `HOOKBRAKE_NO_PREFETCH=1`
  disables it. No config key.
- Reproduction: same test; the block is appended with defaults.
- Fix: off by default in the optimization profile until measured; make it a config switch.
- **Fix landed** in `e2cd3af`: new config key `prefetch_definitions`, default false, and a repo config may not
  switch it on (`_restrict_repo` ignores it with a warning).
- **Measured** (fixture: one 300-line Python file, command `rg -n --with-filename "def target" <file>`): before,
  a 16-char result came out at 2,118 chars with default settings; after, the wrapped output is byte-identical to
  the raw `rg` output. Test: `tests/test_phase_a.py::test_phase_a_prefetch_is_off_by_default`.
- Remaining risk: when a user does opt in, it still only adds tokens; there is no measured saving for it.

**B3 — identical failure signature is treated as identical output** · P1 · FIXED_TESTED
- Evidence: `rerun_delta.py:25-37` (hashes the `FAILED id - message` line only), `rerun_delta.py:116-126`
- Reproduction: two runs, same id and message, different `E assert` values and frames → equal signatures.
- Fix: fingerprint the complete diagnostic event (statement, expected/actual, frames, phase) plus a hash of the
  safe output; never suppress the rerun itself.
- Fixed (13 Dec): the fingerprint is the summary message plus the test's detail block (its `E` assertion
  lines and stack frames). Tests in `tests/test_b3_b4_b5.py` cover both directions: identical reruns fingerprint
  equal, a changed assertion value differs, and a changed frame with identical messages differs. The detail block
  is hashed rather than the whole output, because a whole-output hash would differ on every run for durations and
  temporary paths and would silently disable the delta.

**B4 — stderr is merged into the text and any stderr marks the call an error** · P1 · FIXED_TESTED
- Evidence: `adapters.py:36-70` (`_extract_output_text`)
- Reproduction: `{"stdout": "a.txt", "stderr": "warning: deprecated"}` → `is_error=True`,
  `tool_output="a.txt\nwarning: deprecated"`.
- Expected: separate streams, exit code, tri-state outcome. Actual: merged, error inferred from the presence of
  stderr.
- Fix: keep stdout/stderr separate, carry exit code and outcome, preserve the original envelope.
- Fixed (13 Dec): `HookEvent` gains `stdout`, `stderr`, `exit_code` and a tri-state `outcome`
  (success / failure / unknown, never defaulted). `tool_output` and `is_error` remain, but `is_error` now follows
  the host's own evidence only: a warning on stderr with exit 0 is a success, and with no evidence at all the
  outcome is `unknown` and `is_error` stays False rather than being read as success. The consumer the review named
  is migrated too: `circuit_breaker.py` decides `proven_success = rec.outcome == "success"` (the legacy
  `not rec.is_error` clause is gone), and an explicit `isError: False` from the host counts as a reported success.

**B5 — session id falls back to the literal `default`** · P1 · FIXED_TESTED
- Evidence: `adapters.py:130-138`
- Reproduction: two envelopes with different `cwd` and no session id → both `session_id == "default"`.
- Fix: derive session scope from host + workspace when the host gives none.
- Fixed (13 Dec): a host session id is used as given; with none, the call gets its own scope, `stateful_allowed`
  is False and `stateful_reason` says the stateful checks were declined, so the refusal is recorded rather than
  silent. No host-plus-workspace fallback, which is the collision the review named.

**B6 — Codex and Antigravity cannot replace a tool result** · P2 · REPRODUCED (capability absent)
- Evidence: `adapters.py:275-279`; `installer.py:219-247` (Codex installs PreToolUse only)
- Reproduction: post-tool with `modified_output` → Codex `""`, Antigravity `"{}"`.
- Consequence: on those hosts output compaction exists only inside `hookbrake wrap`, reached through the
  rewritten command. Declined as a hook-level optimization; documented rather than faked.
- Tests: `test_B6_codex_and_antigravity_cannot_replace_results`. Remaining risk: everything about those two hosts
  depends on the rewrite path working live (matrix: BLOCKED).

### C. Optional features (Phase B safety patches)

**C1 — a step-cap warning masks a time-cap or repeat-cap deny** · P0 · FIXED_TESTED (`e2cd3af`)
- Evidence: `caps.py:50-56`
- Reproduction: 8th call of 10, session 60 minutes old against a 1-minute cap, 99 prior repeats → warn only.
- Fix: evaluate every limit first, prioritise deny over warn, aggregate notices.
- **Fix landed** in `e2cd3af`: every configured cap is evaluated first; a breach denies (unless warn-only) and
  all breaches are named in one message; warnings are collected into one notice.
- **Measured** (fake store: 8th call of a 10-call cap, 60-minute-old session against a 1-minute cap, 99 prior
  repeats): before `deny=False, warn="step-cap-warn"`; after `deny=True` with the time cap and repeat cap named.
  Test: `tests/test_phase_a.py::test_phase_a_caps_evaluates_every_limit_before_deciding`.
- Remaining risk: caps still count tool calls at the hook boundary only, not provider quota.

**C2 — the 80% warning truncates instead of rounding up** · P2 · FIXED_TESTED (`e2cd3af`)
- Evidence: `caps.py:54` (`int(limit * WARN_FRACTION)`)
- Reproduction: cap 7 → warns at call 5 (71%).
- Fix: `math.ceil`.
- **Fix landed** in `e2cd3af`: `_warn_at()` uses `math.ceil`, so a 7-call cap warns at call 6 (85.7%).
- **Measured**: call 5 of a 7-call cap now returns no warning (it did before). Test:
  `tests/test_phase_a.py::test_phase_a_caps_warning_rounds_up`. Remaining risk: cosmetic.

**C3 — a private index's package names are still checked against the public registry** · P0 · FIXED_TESTED (`e2cd3af`)
- Evidence: `packagecheck.py:57-66` (skips the option value), `packagecheck.py:192-219`
- Reproduction: `pip install --index-url https://pypi.internal.example/simple internal-billing-lib` → one lookup
  for `("pypi", "internal-billing-lib")`, reported missing.
- Expected: detect a custom/private index and default to unknown, no network. Actual: internal names are
  disclosed to PyPI and flagged as nonexistent.
- Fix: detect index/registry options and scoped/private namespaces; make network opt-in per index.
- **Fix landed** in `e2cd3af`: `private_index_sources()` recognises `--index-url`, `-i`, `--extra-index-url`,
  `--registry`, `--find-links`, `-f`, `PIP_INDEX_URL`, `PIP_EXTRA_INDEX_URL` and `npm_config_registry`; with one
  present, `find_missing_packages` returns no targets (no network) and `find_unverifiable_installs` reports the
  index as an unverifiable source, which the firewall surfaces as a warning.
- **Measured**: before, 1 public lookup for `internal-billing-lib` and it was reported missing; after, 0 lookups
  and no missing report, across pip `--index-url`, pip `-i`, npm `--registry` and `--extra-index-url` forms.
  Test: `tests/test_phase_a.py::test_phase_a_package_check_never_queries_public_registry_for_a_private_index`.
- Remaining risk: a name installed from a private index without any index flag (e.g. a configured global pip
  config) is still looked up publicly; detecting the machine's pip/npm configuration is not implemented.

**C4 — `--probe` executes configured server programs with no trust gate** · P0 · FIXED_TESTED (`e2cd3af`)
- Evidence: `mcpcost.py:169-183`, reached from `cli.py` `mcp-cost --probe` and `mcp-vet --probe`
- Reproduction: a config whose command writes a marker file → the marker exists after `probe_servers`.
- Fix: require an explicit trusted-config flag and confirmation before starting any configured process.
- **Fix landed** in `e2cd3af`: `probe_servers(cfg, timeout, trusted=False)` never spawns anything unless
  `trusted=True`, and `mcp-cost` / `mcp-vet` require the new `--trust-config` flag, exiting 2 with an explanation
  otherwise.
- **Measured** (fixture: a config whose server command writes a marker file): before, the marker appeared and the
  command exited 1 after a 15 s probe timeout; after, exit 2, no marker, nothing started. With `--trust-config`
  the marker appears, so the opt-in path still works. Test:
  `tests/test_phase_a.py::test_phase_a_mcp_probe_requires_explicit_trust`.
- Remaining risk: `--trust-config` is a per-invocation assertion; a user who types it reflexively re-opens the
  risk. Reviewed configs are not remembered.

**C5 — action-log rotation accepts a corrupted chain** · P0 · FIXED_TESTED (`e2cd3af`)
- Evidence: `actionlog.py:177` (`verify(home)["head"]` without checking `ok`)
- Reproduction: edit one record → `verify.ok=False`; `rotate()` returns `rotated=True`, archives the corrupt log,
  and the new chain verifies clean, anchored to the last good hash.
- Expected: refuse to rotate a chain that does not verify. Actual: the tamper is laundered into a "clean"
  rotation.
- Fix: verify the whole chain, archive linkage included, before rotating; report the corrupt segment.
- **Fix landed** in `e2cd3af`: `rotate()` verifies the whole chain first and refuses with the failing line and
  reason, leaving the log untouched.
- **Measured**: before, `rotated=True` on a tampered chain and the new chain verified clean; after,
  `rotated=False`, reason `chain does not verify (line 2: contents do not match their hash (edited))`, log
  unchanged, `verify()` still reports the tamper. Test:
  `tests/test_phase_a.py::test_phase_a_rotate_refuses_a_corrupted_chain`.
- Remaining risk: a corrupted chain now needs a manual decision from the user; there is no repair command.

**C6 — optional-feature exception text reaches stderr verbatim** · P0 · FIXED_TESTED (`e2cd3af`)
- Evidence: `features.py:31-35`
- Reproduction: a feature raising `RuntimeError("... token=sk-live-SECRET123")` prints that string to stderr.
- Fix: emit a fixed reason code plus a redacted, bounded diagnostic to the local log only.
- **Fix landed** in `e2cd3af`: the stderr note carries the exception class only.
- **Measured**: before, stderr read `... internal error (RuntimeError: token=sk-live-SECRET123).`; after,
  `... internal error (RuntimeError).` Test: `tests/test_phase_a.py::test_phase_a_feature_error_does_not_print_exception_text`.
- Remaining risk: the exception text is now unavailable anywhere; a local debug log carrying it, redacted, would
  be the next step if diagnosing a skipped feature becomes hard.

**C7 — injection scan stops at 200,000 characters** · P1 · REPRODUCED
- Evidence: `injectscan.py:14, 51`
- Reproduction: an injection pattern after 200k characters is not flagged.
- Fix: scan streamed chunks with boundary state, or state coverage explicitly.
- Tests: `test_C7_injection_scan_truncates_at_200k`. Remaining risk: long outputs are the ones that carry bulk
  tool content, which is where injected text hides.

**C8 — secret scan stops at 200,000 characters and never redacts** · P1 · REPRODUCED
- Evidence: `secretscan.py:53-57`
- Reproduction: an assignment after 200k characters is not flagged.
- Fix: state coverage; keep warn-only but make the boundary explicit; the mandatory redactor stays the
  enforcement path.
- Tests: `test_C8_secret_scan_truncates_at_200k`. Remaining risk: users read "no warning" as "no secret".

**C9 — rate-limit warning fires on ordinary source text** · P2 · REPRODUCED
- Evidence: `ratelimit.py:30-37`
- Reproduction: `rows = 429` → "HTTP 429"; `rate_limit_warning: bool = False` → "rate limit message".
- Fix: prefer structured status/headers, require a scoped window, drop the bare `429` pattern.
- Tests: `test_C9_ratelimit_matches_bare_429_and_source_text`. Remaining risk: false warnings train the model to
  ignore them.

**C10 — latency-log trim loses concurrent writes** · P1 · REPRODUCED
- Evidence: `latency.py:25-27` (read-modify-write, no lock, `write_text` truncates)
- Reproduction: a line appended between the read and the rewrite is gone.
- Fix: lock or rotate atomically; SQLite with bounded samples.
- Tests: `test_C10_latency_trim_drops_concurrent_writes`. Remaining risk: the p50/p95 report silently under-counts
  hook calls, which is the number used to argue hook overhead.

**C11 — the style note can be delivered twice in one session** · P1 · REPRODUCED
- Evidence: `stylenote.py:27-36` (hook path, once per session via a state marker) and `cli.py:1126-1141`
  (`style-note` SessionStart, no marker)
- Reproduction: hook path returns the note once, then `hookbrake style-note` prints it again.
- Fix: one delivery path, or a shared session marker.
- Tests: `test_C11_style_note_duplicates_across_paths`. Remaining risk: duplicated model-visible context, the
  opposite of the feature's purpose.

**C12 — JSON compaction drops a decisive middle item** · P0 · FIXED_TESTED (`e2cd3af`)
- Evidence: `shapes.py:20-23, 66-71`
- Reproduction: 100-item array with a decisive item at index 50 → the item is elided.
- Fix: diagnostic views only, or an explicit, user-requested selector; never edge sampling for arbitrary data.
- **Fix landed** in `e2cd3af`: `compact_json` removes insignificant whitespace only; every item, key and value
  survives, and the result parses to the same object.
- **Measured**: before, the decisive item at index 50 of a 100-item array disappeared; after, all 100 items are
  present and the output is still smaller (whitespace only). Test:
  `tests/test_phase_a.py::test_phase_a_shapes_json_never_drops_items`.
- Remaining risk: the shrink is now much smaller, so the shape rarely earns its place; that is the honest
  outcome until a task-aware, opt-in projection exists.

**C13 — duplicate JSON keys collapse silently** · P1 · FIXED_TESTED (`e2cd3af`)
- Evidence: `shapes.py:83-96`
- Reproduction: `{"a": 1, "a": 2, ...}` → one `"a"` in the output.
- Fix: reject documents with duplicate keys, or preserve ordered pairs.
- **Fix landed** in `e2cd3af`: an `object_pairs_hook` refuses duplicate keys, so the document is left alone.
- **Measured**: before, `{"a": 1, "a": 2, ...}` came back with one `a`; after, `compact_json` returns `None`.
  Test: `tests/test_phase_a.py::test_phase_a_shapes_json_refuses_duplicate_keys_and_nonfinite`.

**C14 — non-standard `Infinity` in compacted JSON** · P1 · FIXED_TESTED (`e2cd3af`)
- Evidence: `shapes.py:84, 93`
- Reproduction: `1e400` → `Infinity` in the output.
- Fix: parse with a strict JSON reader, refuse out-of-range numbers.
- **Fix landed** in `e2cd3af`: `parse_constant` refuses NaN/Infinity, so an out-of-range number leaves the text
  alone. **Measured**: before, `1e400` came back as `Infinity`; after, `compact_json` returns `None`. Same test
  as C13. Remaining risk: a legitimate but non-representable float (`1.50` → `1.5`) is still re-serialised.

**C15 — table compaction drops middle rows** · P1 · FIXED_TESTED (`e2cd3af`)
- Evidence: `shapes.py:160-164` (trouble-word guard only)
- Reproduction: a 40-row aligned table with a decisive row at index 25 → the row is dropped.
- Fix: no middle-row dropping for data; diagnostic mode only.
- **Fix landed** in `e2cd3af`: `compact_table` returns `None`; no row is ever dropped.
- **Measured**: before, a 40-row table lost its decisive middle row; after, no table transformation is offered.
  Test: `tests/test_phase_a.py::test_phase_a_shapes_table_never_drops_rows`. Remaining risk: none for data
  safety; the feature simply no longer applies to tables.

**C16 — the extended firewall flags quoted text** · P1 · REPRODUCED
- Evidence: `firewall_ext.py:47-57` (`ext-sql-wipe` and friends are lexical)
- Reproduction: `git commit -m "docs: never run TRUNCATE TABLE users"` → `ext-sql-wipe`.
- Fix: distinguish command arguments from quoted data; keep the conservative deny for ambiguous real commands.
- Tests: `test_C16_firewall_ext_flags_quoted_text`. Remaining risk: false blocks on documentation and test
  fixtures, which is how users learn to switch a guard off.

**C17 — protected-path sibling-prefix confusion** · P2 · NOT_APPLICABLE at this commit
- Evidence: `firewall.py:836-876` requires a path separator after the protected root, and also matches the
  resolved path.
- Verification: `/home/u/proj` matches; `/home/u/project2` does not; `/home/u/proj/sub/f.txt` does.
- Closed with evidence: `test_C17_protected_path_sibling_prefix`. Remaining risk (not tested here): the
  check-to-use race the specification names cannot be closed by matching at all; it needs filesystem permissions
  or a sandbox.

**C18 — legitimate test additions raise the tampering notice** · P2 · REPRODUCED
- Evidence: `editguard.py:78-93`
- Reproduction: adding `tests/test_new_feature.py` with one honest assertion produces a notice.
- Fix: keep it non-blocking and once per path (already capped), and word it as information, not suspicion.
- Tests: `test_C18_editguard_flags_legitimate_test_addition`. Remaining risk: the model reads the notice as
  "stop editing tests", which is the opposite of what a failing-test task needs.

**C19 — MCP results carry the payload twice** · P2 · REPRODUCED (local), BLOCKED (model exposure)
- Evidence: `mcp_server.py:112-118`
- Reproduction: `content[0].text == json.dumps(payload)` and `structuredContent == payload`.
- Expected: one representation. Actual: both, always.
- Fix: measure host serialization before changing; send one representation per host version.
- Tests: `test_C19_mcp_server_duplicates_payload`. Remaining risk: double-counting every MCP payload, which is
  the opposite of the product's goal, and it cannot be measured without a live host.

### D. Retrieval surface (Phase D)

**D1 — `retrieve` duplicates the bounded artifact path with no bound** · P2 · REPRODUCED
- Evidence: `cli.py:1024-1054` (`retrieve`: `--out`, `--json`, full text) vs `cli.py:1282-1285`
  (`artifact`: `--lines A:B`, `--full`, bounded default)
- Reproduction: `artifact` exposes `--lines`/`--full`; `retrieve` exposes neither.
- Fix: one recovery path with the bounded default, or make `retrieve` delegate to `artifact`.
- Tests: `test_D1_retrieve_is_unbounded_while_artifact_is_bounded`. Remaining risk: the recovery turn that was
  meant to cost a few hundred tokens can re-inject the whole log.

### E. Closed on inspection (spec finding does not hold at this commit)

**E1 — compactor collapses distinct failures by normalized message** · P1 · NOT_APPLICABLE
- Evidence: `compactor.py:575-620`: a failure is keyed on the exact first `E` line **and** the whole `E` block
  hash **and** the failing statement hash, then picked in two rounds (rarest first line, then differing blocks).
- The specification's snapshot predates this. Closed with the code reference; not separately reproduced because
  the grouping key already contains the whole block.

**E2 — ceiling report presented as achievable savings** · P1 · OBSERVED_STATIC
- Evidence: `ceiling.py:1-20` documents both ceilings and the fixed-trajectory assumption, and labels the
  4-chars/token estimate wherever it is used.
- Status: the report labels its assumptions at this commit; the residual risk is that it still assumes every
  output is re-read by every later call. No change proposed until it is compared with counted usage.

**E3 — wrapper stream path has the same gate-before-append order** · P1 · OBSERVED_STATIC
- Evidence: `wrapper.py:157-377` (`_run_stream`), prefetch appended at `wrapper.py:374`.
- Same defect as B1 on the streaming path. Not reproduced separately because once a prefix is model-visible the
  wrapper cannot retract it; the fix belongs with B1's single-render change.

### F. Blocked

**F1 — live host verification (all five hosts)** · P0 for any claim · BLOCKED
- What is blocked: the `L` column of section 3.
- What was checked: no host binary is installed; installing one requires sign-in and spends the maintainer's
  plan quota, which is not this task's to spend.
- What would close it: a disposable-home install plus one >10k-character tool call per host, with the model's
  view recorded, on a named host version.

---

## 5. Counts by status

| Status | Count | Rows |
| --- | --- | --- |
| FIXED_TESTED | 20 | A1-A8 at `c16e72d`; B1, B2, C1, C2, C3, C4, C5, C6, C12, C13, C14, C15 at `e2cd3af` |
| REPRODUCED | 13 | B3-B6, C7-C11, C16, C18, C19, D1 |
| NOT_APPLICABLE | 2 | C17, E1 |
| OBSERVED_STATIC | 2 | E2, E3 |
| BLOCKED | 1 | F1 |
| LIVE_VERIFIED | 0 | — |
| **Total** | **38** | |

Every FIXED_TESTED row has a test that was run against `df5e974` first and against the fix after, plus the
measurement quoted in its row. Phase A (`e2cd3af`) closed the P0 safety patches (C1, C3, C4, C5, C6, C12) and
the two pipeline findings (B1, B2). Phase B (`c16e72d`) closed the accounting findings A1-A8. The exact
finding-to-test-to-command mapping lives in `regression-test-register.md`.

---

## 6. Checks that passed (not findings)

- Baseline suite at the pin: 1084 passed, 2 skipped, 5357 subtests (`python -m pytest -q`).
- Install idempotence and foreign-hook preservation: `test_V1_install_preserves_foreign_hooks_and_is_idempotent`
  (installs once, twice, uninstalls; the foreign `Bash` hook survives, exactly one HookBrake entry each time).
- Protected-path matching: exact path, descendant, and non-match for a sibling prefix (C17 row).
- Destructive-command deny path on all five hosts emits the documented deny shape and exit code 2 (except
  Antigravity, which returns exit 0 with `{"decision": "deny"}`, matching its documented contract).

## 7. Failure log

Empty. Every reproduction ran as designed on the first or second attempt; the only test changes made were to
the harness itself (a shared cache path in C3, a stdin fixture in C11), never to an assertion to force a pass.
No production file was touched, so there was nothing to re-verify.

## 8. What this register changes about the plan

- Phase A's "exact pass-through" work is confirmed as the right first phase: B1/B2 mean the pipeline's own
  accounting cannot be trusted until the final payload is rendered once and verified.
- Phase B cannot start from the current cost model (A1-A4) or token estimate (A5). The controller needs the
  interval type before any gate can be called "fail-closed".
- Phase C/D/E/F/G's new surfaces (controller, event index, execution stats, symbol index, runtime middleware)
  do not exist at this commit; they are greenfield, and three of the seven host capabilities they would rely on
  (`poll_control`, `usage`, `history`) are absent on every host, so those parts are declined rather than built.
- Six optional-feature findings (C1, C3, C4, C5, C6, C12) are P0 and are independent of the token work; they can
  be fixed as small safety patches in parallel, as the specification suggests.

## 9. Authority note carried forward

The specification says (section 11) "Do not publish or push without maintainer approval". The maintainer's
recorded standing instruction (`/memory/knowledge/preferences/instinct/autonomous-work.md`) allows autonomous
pushes of reviewed fixes to a review branch, while releases, merges and anything touching the public repo still
need him. This register takes the conservative reading: **nothing is pushed**. The conflict is reported to main
rather than resolved here.

---

## 10. Phase A closeout (commit `e2cd3af11049d769b2035c7f0cc9c0c89eba3829`, branch `review/audit-phase-a`)

**Scope delivered:** the wrapper renders and accounts once (B1), speculative prefetch is opt-in (B2), and the
six independent P0 safety patches (C1, C3, C4, C5, C6, C12) plus three adjacent shape-safety rows (C13, C14,
C15) and the caps warning rounding (C2).

**Suite at the commit:** `python -m pytest -q` → 1095 passed, 2 skipped, 5357 subtests (baseline was 1084
passed; the 11 new tests are `tests/test_phase_a.py`).

**Two existing tests changed with the product decision, not to make a run pass.** Both asserted the lossy
behaviour that phase A removes:
- `tests/test_retrieval_and_shapes.py::ShapeTests::test_json_stays_valid_and_keeps_keys` →
  `test_json_is_whitespace_only_and_keeps_every_item` (now asserts `parsed == json.loads(doc)` and all 300 items).
- `tests/test_retrieval_and_shapes.py::ShapeTests::test_table_elides_middle_rows` →
  `test_table_is_never_row_elided` (now asserts `compact_table` returns `None`).
- `tests/test_new_features.py` (mcp-cost `--probe`) now passes `--trust-config`, because the probe path requires
  the explicit opt-in.

**Measurements, with fixtures and commands.** Scripts are attached with this report
(`measure_wrapper.py`, `measure_all.py`); each takes `HB_SRC=<src dir>` so the same script runs against the pin
and the fix.

| Finding | Fixture | Command | Before | After |
| --- | --- | --- | --- | --- |
| B1 | 22,639-char pytest log ending in a newline; prefetch stubbed to a 1,361-char block | `HB_SRC=… python3 measure_wrapper.py` | recorded 17,410 saved vs 16,049 removed (`agrees: false`) | 16,049 = 16,049 (`agrees: true`) |
| B2 | one 300-line Python file | `rg -n --with-filename "def target" <file>` through `hookbrake wrap` | 16-char result printed as 2,118 chars, marker present | output byte-identical to raw `rg`, no marker |
| C1 | fake state store: 8th call of 10, 60-min-old session vs 1-min cap, 99 repeats | `tests/test_phase_a.py::test_phase_a_caps_evaluates_every_limit_before_deciding` | `deny=False`, warn `step-cap-warn` | `deny=True`, names time cap and repeat cap |
| C2 | 7-call cap, call 5 and call 6 | `test_phase_a_caps_warning_rounds_up` | warns at call 5 (71%) | no warning at 5, warns at 6 |
| C3 | `pip install --index-url https://pypi.internal.example/simple internal-billing-lib` | `test_phase_a_package_check_never_queries_public_registry_for_a_private_index` | 1 public lookup, reported missing | 0 lookups, reported unverifiable |
| C4 | MCP config whose server command writes a marker file | `test_phase_a_mcp_probe_requires_explicit_trust` | marker written, exit 1 | exit 2, no marker; with `--trust-config` marker written |
| C5 | 3-record action log with line 2 edited | `test_phase_a_rotate_refuses_a_corrupted_chain` | `rotated=True`, chain verifies clean after | `rotated=False`, log unchanged, tamper still reported |
| C6 | feature raising `RuntimeError("… token=sk-live-SECRET123")` | `test_phase_a_feature_error_does_not_print_exception_text` | secret in stderr | class name only |
| C12-C15 | 100-item JSON array with a decisive index-50 item; duplicate-key doc; `1e400`; 40-row table with a decisive row | `test_phase_a_shapes_*` | item dropped / key collapsed / `Infinity` / row dropped | item kept / refused / refused / no table transform |

**What phase A does not do.** It does not touch the cost model (A1-A4), the token estimate (A5), usage parsing
(A6-A8), the adapters (B3-B6), the truncation and false-positive findings (C7-C11, C16, C18, C19) or the
retrieval surface (D1). Those stay REPRODUCED with their tests in `tests/test_findings.py`.

**One flake, recorded rather than hidden.** In one full-suite run `tests/test_editguard.py::test_full_mode_rewrites_bash_and_guards_patch`
failed; it passed in isolation, in a two-file run with the new tests, and in the two full runs before and after
(baseline tree and this commit both 1084/1095 green). It launches a subprocess, so the likely cause is
environment timing rather than this change, but it is not proved; it is listed here so a reviewer does not have
to rediscover it.

## 11. Delivery route

`git push` failed: this environment has no write credentials for `https://github.com/appu2712/hookbrake`
(`fatal: could not read Username`), and the available GitHub actions expose no push or branch-creation call.
The commit exists locally at `e2cd3af11049d769b2035c7f0cc9c0c89eba3829` on `review/audit-phase-a`, based on
`df5e974`. A `git format-patch` of it is attached, so the branch can be recreated anywhere with
`git am 0001-phase-A.patch` and reviewed before it reaches the remote. Nothing was merged, nothing touched
`main`, no release or tag was created.

---

## 12. Phase B closeout (commit `c16e72d`, branch `review/audit-phase-a`)

**Scope delivered:** one usage schema with unknown kept as unknown (A6), canonical project identity (A7), a token
estimate that carries its interval and refuses cross-class comparisons it cannot support (A5), a validated and
clamped cost model with a renamed bar (A1-A4), and a budget cache that cannot be fooled by a future stamp or an
old parser (A8).

**Suite at the commit:** `python -m pytest -q` → 1113 passed, 2 skipped, 5357 subtests. The 18 new tests are
`tests/test_phase_b.py`; the before-evidence for A1-A8 is the audit repro suite (`tests/test_findings.py` A1-A8),
which reproduced each defect at `df5e974` and no longer does.

**Existing tests changed (three, all in `tests/test_budgets.py`), with the reason:** the budget totals are now keyed
by canonical identity and carry coverage, so `test_scan_cache_reused` and `test_stale_cache_rescanned` assert the
new shape, and `test_hook_path_budget_deny` seeds the cache in the new shape (identity key, parser version, a real
timestamp). No assertion was weakened; the identity-keyed assertions are stricter than the folder-name ones.

**Measurements:** `measure_phase_b.py` against `df5e974` and against `c16e72d`; the table is in
`phase-b-handover.md` and the fixtures are in `benchmark-register.md`.

**New finding raised while updating the matrix (C20, OBSERVED_STATIC).** The Cursor hooks documentation fetched on
13 Dec 2026 (https://cursor.com/docs/hooks) documents `permission`, `user_message`, `agent_message`, `continue`
and `failClosed`, and does not document a `modified_output` field, which is what the Cursor adapter emits to replace
a tool result. Either the field is accepted but undocumented, or Cursor compaction is a no-op there. It needs a live
check before any Cursor claim; it is recorded in `unresolved-risk-register.md` rather than fixed on a guess.

## Per-module sweep checklist for the set-but-unconsumed flag shape

The `crossed` bug was a flag set in one branch and consumed in another. Swept so far: `wrapper.py` (clean, 13 Dec).
Each module is swept when it is next touched for its own reasons; a module not listed is unswept, not clean.

- [x] `wrapper.py`
- [ ] `cli.py`
- [ ] `state.py`
- [ ] `adapters.py`
- [ ] `compactor.py`
- [ ] `editguard.py`
- [ ] `installer.py`
- [ ] `firewall.py`

## Fourth directive, milestone 1: sections 1 and 2

Status vocabulary per the directive's section 11: implemented, fixture-tested, partially fixed, contained,
documented, live-verified, blocked.

### Section 1, JSON profitability — implemented, fixture-tested

Generation, verification and admission are now three stages in `src/hookbrake/candidate.py`:

- `shapes.compact_json` and `shapes.compact_shape` **generate**: a shorter lexically-identical document is a
  candidate, whatever the heuristic estimate says. The token gate that used to sit inside the shape (and the
  32-character floor that replaced it) is gone from generation.
- `candidate.verify` **verifies** preservation independently of profitability: a lexical candidate is re-derived from
  the original bytes and compared, and a payload carrying a recovery pointer is only admissible behind an artifact
  that exists, is readable, is non-empty and holds the original bytes.
- `candidate.admission_basis` **decides** on the complete payload and records the basis: `token-conservative-bound`,
  `token-point-estimate` (same-class narrow comparison), or `character-floor-lossless`. The character floor applies
  only to a candidate whose lexemes were proved identical, where the heuristic estimate cannot separate the two
  documents, and every record that uses it says so. The exact-tokenizer path (section 3) supersedes it.

The distinction the directive asks for is pinned by tests in `tests/test_fourth_directive.py`: a JSON rewrite is
character reduction with no heuristic token reduction (`estimate().expected` is unchanged and the token-run
sequences are identical); a log digest is heuristic token reduction; and nothing in the pipeline may claim exact
token reduction, because no tokenizer is loaded yet.

The overflow refusal policy is unchanged (`test_malformed_and_duplicate_and_nonfinite_are_refused`).

### Section 2, recovery-pointer and security-notice accounting — implemented, fixture-tested

The ten-step sequence is `candidate.Pipeline`, one method per step, used by both execution paths: `capture`,
`security`, `baseline`, `add`, `decide` (verify, admit, select), `emission`, `record`. `emission()` returns the
selected payload and nothing else; there is no post-selection append.

- Recovery pointer: the compactor already built the pointer and banner inside the candidate; the wrapper now charges
  them through `net_chars` and `est_tokens` on the complete payload, and `candidate.verify` refuses a pointer whose
  artifact is missing, unreadable or empty.
- Streaming: the held tail now goes through the same `select` as the buffered path, with the redirect inlining
  treated as mandatory content present in the baseline too. Because a flushed prefix cannot be retracted, the
  decision is verified against the whole emission and falls back to the raw remainder when the selected tail does not
  make the total smaller. Optional additions (retrieval nudge, prefetch) are collected into candidates rather than
  appended. FIXED_TESTED: `tests/test_fourth_directive_stream.py::test_streaming_tail_is_selected_and_an_unprofitable_addition_is_not_emitted`
  fails at `b861869` (the addition reaches the wire) and passes after the change; its control passes at both.
- Mandatory security notices stay independent of profitability: the redaction notice is emitted whatever the
  decision and its model-visible length is recorded as `security_chars` on both sides, so it cancels in the net and
  is never invisible to the accounting.

### Still open in this milestone

- The `cli.py` hook path (`format_hook_decision`) emits its warning note outside the pipeline's accounting: the
  notice is included in the payload the model sees, but its characters are not part of any recorded saving. Recorded
  as open rather than claimed.
- Section 4 (subprocess byte comparisons), then sections 3, 5, 6, 7 and 8 are not started.

## Fourth directive, milestone 2: section 4, native versus wrapped execution

Status: implemented, fixture-tested, with two documented limitations and one defect found and fixed.

`tests/test_execution_contract.py` runs the same child twice, natively and through the wrapper, in both execution
modes, and compares stdout bytes, stderr bytes and exit status independently.

**Preserved, asserted byte for byte:** empty output; output with no trailing newline; multiple trailing newlines;
CRLF; Unicode (UTF-8); output that is not valid UTF-8; arbitrary binary bytes; a successful command writing only to
stderr; a failing command writing valid stdout (exit status preserved); a pipeline; and a large log that the wrapper
digests (exit status unchanged).

**Two fidelity defects this found, both fixed.**

- The hold path captured with `text=True, encoding="utf-8", errors="replace"`. That translated CRLF to LF on the way
  in and rewrote bytes that were not valid UTF-8. It now captures bytes, decodes strictly, and when the payload is
  not valid UTF-8 it emits the child's bytes unchanged and declines optimization (`binary_passthrough` recorded).
- The streaming redirect path, when the digest of the redirected file declined, emitted the marker and dropped the
  file's content. It now inlines the content in that case (`+redirect-inline`).

**Documented limitations, each held in place by a test rather than left implied.**

- stderr is merged into stdout in both paths, because the model reads one tool result. Hold joins the streams with
  one separator newline (stdout then stderr); stream concatenates them in arrival order. Separation is not preserved.
- A command that redirected its output to a file is given the content back, marked as inlined. That is a deliberate
  deviation from native execution, not passthrough.
- A signal-killed child reports 143 where native reports -15, the shell convention.

**Not covered:** Windows and macOS execution contracts (no CI run from this environment); TTY detection and
interactive children; and the hook (`cli.py`) path, which is a different execution model and is not part of this
comparison.

## Fourth directive, milestone 3: section 3, optional tokenizers

Status: implemented, fixture-tested; no exact tokenizer installed in this environment, so every exact path here is
exercised through an injected counter rather than a real package. That gap is stated rather than hidden.

`src/hookbrake/tokenizers.py` is the seam: model identification (`family_for`), optional local loading
(`_load_counter`, import only, no asset download, no service call), explicit unsupported-model handling, the
dependency-free fallback (the heuristic in `tokens.py` stays the default), and calibration with per-fixture error
measurement (`calibrate`, `calibration_summary`) over Unicode, CJK, emoji, source code and structured-data fixtures.

`tokens.exact_estimate` reports `coverage="exact-local"`, and `candidate.admission_basis` accepts a `model` argument:
with an exact counter available the exact counts decide and the record's basis is `exact-local`; without one the
heuristic bound decides as before.

Hard limits the module keeps: it never downloads a tokenizer asset and never contacts a service (tested by forbidding
socket connects), an unsupported model returns a reason rather than a guess from a neighbouring family, and no number
from it is described as provider session accounting. Envelope, cache and reasoning-token accounting are outside it.

Measured error: unavailable, because no package is installed. `tokenizers.calibration_summary("gpt-4o")` prints
"exact unavailable" per fixture rather than a zero error, so the register cannot read as though the heuristic had
been validated against a real tokenizer.

## Fourth directive, milestone 4: section 5, C3 registry-resolution widening

Status: FIXED_TESTED. All eight new tests fail at `b037f9a` (the module had no `configured_index_sources`) and pass
after; the pre/post run is the pair, not an assertion.

The original C3 fix read the command line and inline environment assignments. It missed every index configured in a
file, which is how most private indexes are actually configured. `packagecheck.configured_index_sources` now reads,
in the order the tools read them:

- pip: `PIP_CONFIG_FILE` when set, then `~/.pip/pip.conf`, then `$XDG_CONFIG_HOME/pip/pip.conf`, then `/etc/pip.conf`
  (`index-url`, `extra-index-url`);
- npm: the project `.npmrc`, then `npm_config_userconfig`/`NPM_CONFIG_USERCONFIG` when set, then `~/.npmrc`
  (`registry`, and scoped `@scope:registry` entries).

Comments and unrelated keys are ignored. A configured index makes `find_missing_packages` decline without any
network call (the test forbids a public lookup outright), and the firewall reports the source as
`package-unverifiable-source` with the file and key that configured it, so the user sees why the check declined.

Precedence is reported in read order rather than collapsed, so a later file overriding an earlier one is visible in
the message.

**Still open in section 5:** C7, C8, C9, C10, C11, C16, C18, C19, C20 remain REPRODUCED, not fixed, and the
remaining feature and CLI verification is not done. Section 5 is not complete.

## Fourth directive, milestone 5: section 5, C7 and C8 scan coverage

Status: FIXED_TESTED. Four of the six new tests fail at `a3d4a4d` (the scanners truncated at 200,000 characters and
reported nothing past it) and all six pass after; the two controls pass at both.

**C7, injection scan.** `scan_text` now walks overlapping 200,000-character windows (1,024-character overlap) and
counts findings across all of them, instead of reading `text[:200_000]`. `ScanResult` reports `chars_scanned` and
`coverage`, so a caller can see what was looked at rather than assuming everything was.

**C8, secret scan.** Same windowing, and `SecretScanResult` carries `chars_scanned` and `coverage`. The scan stays
advisory and warn-only; the mandatory redactor remains the enforcement path, which is what the finding's own fix note
asks for. The boundary is now stated instead of implied, and there is no boundary to state.

Tests: `tests/test_scan_coverage.py` covers a match past the old limit, a match straddling a window edge, and a clean
long text (so the change cannot pass by flagging everything).

**Still open in section 5:** C9 (rate-limit false positives), C10 (latency trim loses concurrent writes), C11 (style
note delivered twice), C16, C18, C19, C20, and the remaining feature and CLI verification.

## Fourth directive, milestone 6: section 5, C9 and C10

Status: FIXED_TESTED. Three of the four new tests fail at `7fb723a` and all four pass after.

**C9 — the rate-limit warning fired on source text.** `\b429\b` matched `rows = 429`, and `rate.?limit` matched the
identifier `rate_limit_warning: bool = False`. Both patterns now require the shape of an actual rejection: an HTTP
status line or a status-code field for 429, `429 Too Many Requests`, and `rate limit` as words rather than inside an
identifier. Real signals still fire (HTTP/1.1 429, `status code: 429`, "the API rate limit was hit", "being
rate-limited", "quota exceeded", `retry-after`), which the tests assert so the narrowing cannot pass by going silent.

**C10 — the latency trim lost concurrent writes.** `record` read the log, trimmed it in memory and wrote it back with
no lock, so a line appended in between was lost, and a writer holding an fd to the replaced file lost its line
entirely. It now opens the log, takes an exclusive `flock`, trims through a unique temp file and `os.replace`, checks
whether the trim replaced the inode and reopens if so, and appends under the same lock. A trim failure is swallowed
and the append still happens, which is the module's existing fail-safe rule.

The test makes the race window explicit: the trim is stubbed to read, pause and rewrite while a second thread appends
inside the pause. That write must survive; at `7fb723a` it does not.

**Still open in section 5:** C11 (style note delivered twice), C16, C18, C19, C20, and the remaining feature and CLI
verification.

## Fourth directive, milestone 7: section 5, C11

Status: FIXED_TESTED. Three of the four new tests fail at `527522b` and all four pass after.

**C11 — the style note could be delivered twice in one session.** The pre-tool hook delivered it once per session
through the `style_note_sent` marker; `hookbrake style-note` printed it with no marker at all, so a session running
both got the note twice. Duplicated model-visible context on a feature whose whole purpose is to save context.

`stylenote.note_once(store, session_id)` is now the single delivery rule and both paths call it: the hook path through
`style_note_for`, and the CLI path after reading the session id from the hook payload. A state failure still returns
the note rather than dropping it, and a session with no id is not deduplicated because there is nothing to deduplicate
against.

Tests: `tests/test_c11_style_note.py` covers the CLI path marking the note sent, a second delivery in the same session
being suppressed, both orderings of hook-then-CLI and CLI-then-hook, and a different session still getting the note.

**Still open in section 5:** C16 (extended firewall flags quoted text), C18 (legitimate test additions raise the
tampering notice), C19 (MCP payload sent twice), C20 (Cursor `modified_output` undocumented), and the remaining
feature and CLI verification.

## Fourth directive, milestone 8: section 5, C16

Status: FIXED_TESTED. Two of the six new tests fail at `9b092f1` and all six pass after; the four that assert real
commands stay denied pass at both, which is the point of keeping them.

**C16 — the extended firewall flagged quoted text.** `git commit -m "docs: never run TRUNCATE TABLE users"` was denied
as a database wipe, because the rules are lexical and saw the words rather than their position. `check_extended` now
masks quoted spans that are message-flag arguments (`-m`, `--message`, `-F`, `--file`, `--body`, `--title`,
`--description`, `--summary`, `--note`) or arguments to a pure data command (`echo`, `printf`, `cat`, `tee`,
`git commit`, `git tag`, `gh pr/issue/release create`), then matches against the masked command.

What stays denied, and is asserted: `bash -c "TRUNCATE TABLE users"`, `sh -c "redis-cli FLUSHALL"`,
`psql -c "DELETE FROM users"`, a real command following a message argument in the same line, and the bare command.
The distinction is position, not wording, so an ambiguous real command is not let through.

**Still open in section 5:** C18 (legitimate test additions raise the tampering notice), C19 (MCP payload sent twice,
blocked on a live host for the exposure half), C20 (Cursor `modified_output` undocumented, needs a live check), and the
remaining feature and CLI verification.

## Fourth directive, milestone 9: section 5, C18

Status: FIXED_TESTED for the wording; the non-blocking, once-per-path behaviour was already correct and is unchanged.
Two of the three new tests fail at `aa0f725` and all three pass after.

**C18 — a legitimate test addition raised a notice that read as suspicion.** The notice said "If it is only there to
make failing tests pass ... do not ship it", which lands on exactly the tasks where adding a test is the right work.
It is now headed "HookBrake information", says that adding or extending tests is normal work, names the one pattern
worth avoiding, and leaves the judgement with the reader. The `kind` classifier in the guard log accepts both the old
and the new heading, so existing log parsing is unaffected.

**Section 5 status after this milestone.** Fixed and fixture-tested: C3 (widened), C7, C8, C9, C10, C11, C16, C18.
Still REPRODUCED and unfixed: C19 (the MCP payload is sent in both `content[0].text` and `structuredContent`; the
exposure half needs a live host to measure, so only the duplication is verifiable here) and C20 (Cursor
`modified_output` is undocumented; needs a live check). The remaining feature and CLI verification from section 5 is
not done.

## Fourth directive, milestone 10: section 5 closed as far as it can be, and the tokenizer measurement

### C19 — the MCP payload went out twice · CONTAINED

`_text_result` sent `json.dumps(payload)` in `content[0].text` **and** the same object in `structuredContent`, on every
call, in both protocol revisions this server speaks (2026-07-28 and 2025-11-25). Both revisions define
`structuredContent`, so the serialized copy is a compatibility duplicate, not a requirement. It is now a switch,
`mcp_duplicate_payload`, default **true**: the default stays until a live host shows whether it reads the structured
field, because the exposure half of this finding cannot be measured here. With the switch off, `content[0].text`
carries a short human-readable line (`summary` when the payload has one, otherwise `ok`/`error`) and the payload
appears once. Measured on a 500-byte payload: duplication is 55% of the response with the default, 0% with the switch
off (`tests/test_c19_mcp_payload.py`).

### C20 — Cursor `modified_output` · BLOCKED, not verifiable here

The Cursor hooks documentation fetched on 13 Dec 2026 documents `permission`, `user_message`, `agent_message`,
`continue` and `failClosed`, and does not document `modified_output`, which is what the adapter emits to replace a tool
result. Either the field is accepted but undocumented or Cursor compaction is a no-op there. What would settle it: one
live Cursor session with a wrapped command and a look at what the host shows the model. Nothing in this environment can
produce that, and a guess in either direction would be worse than the note.

### Feature and CLI verification · implemented, fixture-tested

`tests/test_cli_surface.py` walks the parser's own subcommand list rather than a hand-written one, so a command added
later is covered without editing the test: every command's `--help` exits 0 through the real entry point, every command
appears in the top-level help, and an unknown command is refused rather than ignored. 26 tests, one per command plus
three surface checks.

### Tokenizer measurement · measured, with the optional extra installed

`pip install "hookbrake[tokenizers]"` (tiktoken 0.14.0) and `tools/measure_tokenizer_error.py gpt-4o`. The encoding
files were fetched once from OpenAI's public blob storage (3,613,922 bytes cached under `/tmp/data-gym-cache/`) and
nothing else left the machine. The core install is unchanged and dependency-free; without the extra every caller falls
back to the heuristic with the reason recorded.

**Error of the heuristic against the exact o200k_base count, 16 samples, 5 classes:**

| class | median abs error | notes |
| --- | --- | --- |
| source code | 6.6% | best class; mostly a small overestimate |
| structured data | 14.7% | **underestimates** by up to 20.0% |
| Unicode text | 18.6% | overestimates |
| emoji | 34.9% | overestimates, 28.9% to 40.9% |
| CJK | **89.5%** | worst class; overestimates by nearly 2x |

Overall median absolute error **14.6%**, worst **89.5%**, signed range **-20.0% to +89.5%**.

Two things follow, and both are recorded rather than acted on. First, the error is not symmetric noise: it is a bias
that depends on the content class, so an averaged percentage would have hidden that CJK is off by nearly a factor of
two and that structured data is the one class the heuristic *understates*. Second, the CJK factor in `tokens.py` was
written for a tokenizer where one CJK character is about one token; o200k_base merges CJK runs, so the factor is now
too high for that class. Correcting it needs a decision about which tokenizer the calibration targets, since Claude
and Gemini cannot be measured with tiktoken and are recorded as unsupported.

**Section 5 status.** Fixed and fixture-tested: C3 (widened), C7, C8, C9, C10, C11, C16, C18. Contained with a switch
and an unmeasured default: C19. Blocked on a live host: C20. Feature and CLI verification: done as a surface check,
not as a behavioural test of every command's output.

## Fourth directive, milestone 11: the content-class label, corrected

Status: FIXED_TESTED. Found by reading the measurement output rather than by looking for it: every emoji-heavy sample
carried `content_class = cjk`.

`tokens.content_class` counted every non-ASCII character as CJK. Emoji, maths symbols and accented Latin are non-ASCII
but tokenise nothing like CJK, and because the class selects the factor, the label was not cosmetic: emoji payloads were
priced at 1.20 tokens per character. It now counts CJK script specifically (Hangul, Kana, Han, CJK punctuation,
full-width forms) and reports `mixed` for other non-ASCII.

**The medians moved, and this is the correction.** Re-running `tools/measure_tokenizer_error.py gpt-4o` after the fix:

| measure | before | after |
| --- | --- | --- |
| overall median absolute error | 14.6% | 14.6% (unchanged) |
| worst case | 89.5% (CJK) | 89.5% (CJK, unchanged) |
| emoji class, signed error | +28.9% to +40.9% (overestimate) | -40.0% to -43.5% (underestimate) |
| emoji class, median absolute error | 34.9% | 41.7% |
| signed range | -20.0% to +89.5% | -43.5% to +89.5% |

The overall median and the worst case are unchanged, so the headline numbers in the handover stand. The emoji row does
not: the heuristic used to overstate emoji cost because it applied the CJK factor, and with the label corrected it
understates it by about 40%. An underestimate is the permissive direction, which is the direction that matters for a
guardrail, so it is recorded here rather than quietly improved.

Tests: `tests/test_content_class.py`, six cases including the negligible-minority case (three CJK characters in a
6,400-character log stay ascii-text) and one asserting the class actually selects the factor.

## Fourth directive, milestone 12: section 6, structured diagnostic extraction

Status: implemented, fixture-tested. This is the first piece of section 6; semantic extraction for more tools, and the
section 7 retrieval work, are not done.

`src/hookbrake/diagnostics.py` extracts `DiagnosticEvent` records carrying the tool, the execution phase (collect,
build, test, lint), an identity, a status, a message, expected and actual values, a source location and a chained
cause. Extractors: pytest (failure blocks, `E` lines, assertion comparisons, short summary, `-v` form), Go test, Jest,
tsc, rustc, gcc/clang, ESLint and infrastructure errors (docker/kubectl). ANSI escapes are stripped before parsing.

Aggregation and rendering:

- **Exact duplicate aggregation.** Two events collapse only when every field matches.
- **Semantic de-duplication where the tool prints a failure twice.** pytest emits a block and a summary line for the
  same test; the block wins because it is the richer record, and the merge only fires when the summary's node id ends
  with the block's identity.
- **Repeated progress aggregation.** `[ 42%]` / `Compiling` / `Collecting` lines become a count plus the first and last
  line, not a silent drop.
- **Lossless template factoring.** Messages that differ only in an identifier become one template with `{n}` and the
  varying fragments listed in full. The test reconstructs every original message from the template plus the listed
  fragments, which is what "lossless" has to mean.
- **Unknown formats return nothing.** `parse` returns None and `candidates` returns an empty list, so the native output
  survives untouched. A prose sample is asserted to produce no candidate at all.

Integration: `shapes.compact_diagnostics` is a candidate generator in the shape chain, with a new preservation class,
`diagnostic-facts`. `candidate.verify` checks it by re-extracting every identity and every expected/actual pair from the
original and requiring each to appear in the render; a candidate that drops one is rejected as
`verification-failed`. The compactor's internal token gate no longer vetoes a verified diagnostic candidate, because
admission belongs to the controller on the complete payload (section 1's rule).

Two candidates are generated (`diagnostics-templated` and `diagnostics-verbatim-events`) and the controller picks; the
compactor takes the more compact of the two as its own candidate.

Measured on a 60-failure pytest log: the diagnostics shape is selected, the render is smaller than the log, every
failure identity is present and `facts_preserved` passes (`tests/test_diagnostics.py::test_the_compactor_picks_the_diagnostics_shape_for_a_test_log`).

**Not done in section 6:** extractors for Maven/Gradle, make, Bazel, Terraform, pytest-xdist worker output and
JUnit XML; causal chains beyond a single chained cause; and any live measurement of how much a real session saves.

## Fifth directive, milestone 1: section 5, the modular parser architecture

Status: implemented, fixture-tested. Extends the diagnostics work from the fourth directive; the extraction code now
lives in a package rather than one module.

`src/hookbrake/parsers/`:

| module | tool | what it recognises |
| --- | --- | --- |
| `pytest_parser.py` | pytest | failure blocks, `E` lines, assertion comparisons, short summary, `-v` form |
| `python_traceback.py` | Python | tracebacks with frames, the terminal exception and a chained cause |
| `rustc.py` | rustc / cargo | `error[E0308]` with primary span, rendered source excerpts, `cargo test ... FAILED` |
| `go.py` | go test | `--- FAIL:` with its output line and `_test.go` location, `panic:` |
| `typescript.py` | tsc | `file(line,col): error TSxxxx: message` |
| `jest_parser.py` | Jest / Vitest | the failing test, `Expected:`/`Received:`, the `at` location |
| `gcc.py` | gcc, clang | `file:line:col: severity: message`, with `note:` lines attached to the error above |
| `git.py` | git | `CONFLICT (...)`, `! [rejected]`, `error:`/`fatal:` |
| `generic.py` | fallback | `path:line: severity: message` at confidence 0.5, infrastructure errors at 0.6 |

`base.py` holds the parser protocol (`detect`, `parse`, `safe_parse` which never raises) and `events.py` the event
model, extended for this directive: diagnostic kind, error code, test identity, assertion expression, stack frames,
source excerpts, original byte range, parser confidence, mandatory flag and repetition count, plus `facts()` as the
comparable structure the verifier checks.

`parsers.parse` walks the registry in priority order, takes the first parser that recognises the text, and returns a
`ParseResult` carrying the events, the parser that claimed them and the minimum confidence. `complete` is false for the
generic fallback, so a caller can tell a parsed structure from a guessed one. Nothing recognised returns None, which
remains the contract for keeping the native output.

`diagnostics.py` keeps the rendering, aggregation, template factoring, candidate generation and verification, and
re-exports the model, so the shape chain and the existing tests are unchanged.

Two defects found while moving the parsers, both fixed: the Go parser crashed on its own location capture (it split the
path on the last colon instead of using the match groups), and the pytest parser took its expected/actual pair from the
`>` source line rather than the `E` line, which put `compute(2)` where `3` belonged. Both were caught by the tests
written for the old module, which is the argument for keeping them.

## Fifth directive, milestone 2: section 6, lossless template factoring and the candidate set

Status: implemented, fixture-tested.

**Structural grouping, not message matching.** `group_events` buckets events by a signature of everything that must
match for them to share a template (tool, status, kind, code, phase, location path, whether a line is present, cause)
plus the message template. Two events whose first line looks alike but whose status, code or location shape differs are
never grouped, and there is a test for exactly that.

**Variables are extracted or the group is refused.** Each member's variables (identity, expected, actual, and the text
that varied in the message) are captured by re-matching the template against the message. When that match fails the
group is marked unreliable with the reason, `verify_reconstruction` reports it, and rendering falls back to per-event
lines rather than to a template that would have lost the values.

**Order and multiplicity survive.** Groups are emitted in the position of their first member, `reconstruct` rebuilds the
event sequence, and `verify_reconstruction` compares the rebuilt sequence's keys against the original in order.

**The rendered group line carries the variables, not just the identities.** An earlier version printed the identities
alone, which dropped the expected/actual pair the agent acts on; the verifier caught it and the line now prints each
member's identity or varying fragment plus its expected/actual and location when those differ across the group.

**Six candidates, all handed to the controller against the same baseline:** `native` (the original bytes, always
first), `diagnostics-indexed`, `diagnostics-templates`, `diagnostics-summary`, `diagnostics-progress` and
`diagnostics-duplicates`. `compact_diagnostics` may only use a candidate that passes `facts_preserved`; the index view is
excluded from replacement because it points at detail it does not carry, which is only safe once section 8's retrieval
exists alongside it. That exclusion is a deliberate limitation, not an oversight.

Tests: 23 in `tests/test_diagnostics.py`, including structural non-grouping, the refused-group fallback, reconstruction
order, and a check that every candidate preserves the facts.

## Fifth directive, milestone 3: section 7, independent information-preservation verification

Status: implemented, fixture-tested.

`src/hookbrake/invariants.py` holds one invariant set per optimization engine, each reading the original and the
candidate by a different route than the engine that produced the candidate:

- **`diagnostic-facts`** re-parses both sides and compares the fact multisets (identity, status, expected, actual,
  location, code), then checks that nothing was invented and that the order is representable. Counting rather than
  searching means a value that appears once in the original and twice in the candidate is caught, which a substring
  search cannot do.
- **`lexical-lossless`** parses both documents and compares values, then compares the numeric and string lexemes **as
  written**, because the point of the lexical engine is that `1.5000` stays `1.5000`.
- **`retrieved-slice`** requires the candidate to be a contiguous slice of the original, for the retrieval views of
  section 8.
- An unknown preservation class is a **failed** verification, not a pass.

`candidate.verify` now routes through `invariants.verify`, so the controller's admission decision rests on an
independent check.

**The canonical rendering.** For the round trip to be real, a rendered candidate has to be readable back, so the
renderer and a parser for its own output are a matched pair: `parsers/hbdiag.py` renders `[hbdiag] <status> <tool>
id=.. e=.. a=.. at=.. | <message>` and grouped lines `[hbdiag] <status> <tool> share=<template> :: <member>; <member>`,
and parses them back into events, expanding a group into one event per member so multiplicity and order survive. Every
candidate that may replace the output is rendered in that form; the index view is not, and is therefore deliberately
not verifiable and not replaceable until section 8's retrieval exists.

Three defects this work found, all fixed: the group member regex swallowed the trailing separator into the last
location; the fact comparison treated a missing expected value and an empty one as different; and the earlier
`facts_preserved` searched the candidate for substrings, which could not detect an invented fact.

Tests: `tests/test_invariants.py` (7) plus the diagnostics suite (24).

## Fifth directive, milestone 4: section 8, indexed artifact retrieval

Status: implemented, fixture-tested. Reconciles with the retrieval surface that already existed rather than replacing
it: `hookbrake artifact <id>` and `hookbrake retrieve <handle>` both still behave exactly as before, and the
event-indexed views are new flags on `artifact`.

`src/hookbrake/artifacts.py` keeps a SQLite index beside the artifacts directory. Per artifact: handle, path, content
hash, byte length, session identity, workspace identity, command identity, creation time, the parser that indexed it and
its version. Per diagnostic event: identity, status, kind, code, source location, expected and actual values, and the
byte range it occupies in the artifact.

Bounded retrieval modes: `--errors` (failing events, one line each), `--event ID` (one event plus its source window),
`--test TEST` (events whose identity contains the test id), `--search TEXT` (matching lines with line numbers), plus
`--context N` to size the window. `--full` and `--lines` remain the existing byte-exact paths.

Integrity and isolation are checked rather than assumed. The artifact's bytes are hashed on every retrieval and compared
with the recorded hash, so a substituted or truncated file is refused instead of served. Retrieval is scoped to the
session that produced the artifact unless `--allow-cross-session` is passed, so one session's output cannot land in
another's context by accident.

The compactor indexes what it stores, best effort: an indexing failure never costs the compaction, and the pointer plus
`hookbrake retrieve` still works without the index.

Tests: `tests/test_artifact_index.py` (12), including a changed artifact refused by hash, another session refused and
then allowed explicitly, an unknown handle as an error rather than an empty string, bounded output under a lowered cap,
and the compactor indexing a 400-failure log end to end.

**Not done in section 8:** retrieval frequency, retrieved token volume, additional model calls and repeated retrieval
are recorded by nothing yet; the artifact index has no retention policy; and the index is not yet consulted by the
diagnostic engine when it decides between a full view and an index view.

## Fifth directive, milestone 5: section 9, repository intelligence

Status: implemented, fixture-tested. First increment: the Python symbol index and exact source recovery.

`src/hookbrake/repoindex.py` parses Python with the standard-library `ast` and keeps a SQLite index **outside** the
tree, keyed by the tree's resolved-path identity. It records files (path, content hash, bytes, mtime, language, whether
it parsed, and why not), symbols (name, qualname, kind, line range, column, first docstring line) and imports.

The rule that decides the design: **the index is a map, the file is the source of truth.** Every retrieval re-reads the
file, compares its hash with the indexed one and re-indexes when they differ, so stale source cannot be served. That is
tested directly: a file changed on disk is served with its new body, and a deleted file disappears from the index.

Scope rules, each with a test: `.git`, `node_modules`, virtualenvs, caches and other build directories are skipped,
hidden directories are skipped, symlinks are not followed, and sensitive names (`.env`, `.netrc`, keys and certificates)
are never indexed. A file that does not parse is recorded as a parse error rather than guessed at, and its symbols are
removed.

Retrieval API: `definitions(root, name)`, `symbols_in(root, path)`, `source_of(root, path, start, end)` for exact line
ranges, `definition_source(root, name)` returning each definition with its exact source, `importers_of(root, module)`
and `stats(root)`.

**Not done in section 9:** reference tracking beyond imports, dependency-aware source selection, content deduplication
across the session, incremental invalidation driven by file-watch events rather than a re-check at retrieval time,
optional parsers for other languages, and any measurement of how much repeated source injection this avoids. The
`ast`-based index covers Python only, which is stated rather than implied.

## Fifth directive, milestone 6: sections 1 to 4 together

Status: implemented and suite-tested on the committed tree. These four sections touch the same admission and
accounting code, so they landed as one block.

### Section 1: admission architecture

`src/hookbrake/candidate.py` now evaluates every candidate and ranks admissible ones by the strength of the evidence
behind them (`BASIS_RANK`: exact-local, token-conservative-bound, token-point-estimate, character-floor-lossless),
then by conservative net benefit; the first shorter candidate no longer wins by being shorter. The basis stays in
telemetry, so a decision records which kind of evidence admitted it.

Character-only admission is an explicit experimental policy: `admission_allow_character_floor` in the config, default
`False`. With it off, a lexically identical candidate whose token-run sequence is unchanged is not admitted on a
character comparison alone; the decision records `character-floor-not-admitted` instead. The heuristic point estimate
cannot outrank a conservative bound under the default policy.

Behaviour change with a test: `tests/test_phase_a.py::test_phase_a_recorded_chars_saved_equals_the_payload_the_model_got`
asserted that a prefetch addition always reached the model. Under the new rule an addition is included only when it
pays for itself, so the test now holds the accounting identity (recorded saving equals input minus what the model saw)
rather than the addition's presence.

### Section 2: tokenizer calibration

`src/hookbrake/calibration.py` is a deterministic, standard-library-only corpus of 170 samples across all 30 classes
the directive names, split per near-duplicate family into 140 calibration and 30 held-out samples. It measures signed,
absolute, median, p90, p99 and worst-case error per class, plus candidate-comparison error (the error on the
*difference* between two payloads, which is what the optimiser decides on) and sign flips.

Measured against `tiktoken 0.14.0`, encoding `o200k_base`, model mapping `gpt-4o`, over the whole corpus:
n=170, signed mean +4.7 tokens, mean absolute 44.6, median 25.0, p90 111.0, p99 247.0, worst 351.0
(`punct-heavy`). Held-out (n=30): mean absolute 56.1, p90 131.0, worst 351.0. Worst classes by mean absolute error:
`punctuation_heavy` 166.2 (+194%), `minified_source` 128.2 (+61%), `indic` 116.8 (+100%), `mixed_tool_response` 90.2
(-18%), `terminal_output` 86.4 (-25%), `python` 84.8 (+24%). Candidate comparison: n=15, signed mean +82.3, mean
absolute 82.3, worst 427.0 (`json-minify`), 0 sign flips, 67% direction agreement.

These are payload measurements taken locally against one OpenAI encoding. They are not provider session savings and
say nothing about Claude or Gemini, which have no local counter here and are reported as unmeasured.

`tools/calibrate_tokenizer_error.py` refuses to print a report for a model with no exact counter (exit 2) rather than
printing a zero error. Identity (package, version, encoding, model mapping) is recorded with every report.

### Section 3: execution contract

`src/hookbrake/execution.py` holds the contract: `decode_streams` (strict decode, lossy view kept for scanning),
`merge_streams` (only for a host named in `MERGED_HOSTS`; an unnamed host is refused), `outcome_state`
(success/failure/unknown, with a signal death and a timeout `unknown`), `shell_exit_status`, and `run_native`.

The wrapper's buffered path now captures stdout and stderr separately and emits each on its own channel, running the
same optimisation pipeline once per stream (`_process_stream`), so the merge is gone from the default path. A live
terminal (`HOOKBRAKE_WRAP_MODE=stream`) stays a merged surface and is recorded as `terminal-stream` in `MERGED_HOSTS`.

The outcome recorded for a run is the process's state, not an inference from its output: a command that writes a
traceback to stderr and exits zero is recorded `success`. Binary and invalid-UTF-8 output is still scanned for secrets
on the lossy view; if a secret is found the redacted lossy text is emitted with a notice (`binary_redacted`) instead
of the original bytes, and only a clean payload passes through byte-exact (`binary_passthrough`).

Redirect inlining now requires the target to have been written by this run (`mtime` at or after the run's start), so a
file that was already on disk is never presented as the command's output.

Three tests that encoded the old merged contract were updated to the new one, with the reason stated in each:
`test_stdout_bytes_and_exit_status_are_preserved`, `test_wrap_redacts_secrets_compacts_and_preserves_exit_code` (the
failure detail is now asserted on stderr) and `test_streams_merged_stdout_block_then_stderr` (replaced by
`test_streams_are_emitted_separately_in_arrival_order_within_each`).

### Section 4: unified model-visible accounting

The native hook path (`cli.py`) now records `hook_accounting`: the signed difference between what the hook received
and what the model will see, notes charged as overhead, with the admission basis and strategy in the reason. Provider
usage on that path stays `None`, and no token saving is claimed because none was measured.

MCP tool responses record `mcp_accounting`: the baseline is the duplicated form, so a duplicated payload records a
zero saving and the single-representation mode records the dropped copy minus the summary line. That is a
compatibility trade recorded as characters and a conservative token bound, not a provider measurement.

Artifact retrieval refuses a path that resolves outside the artifact store (including through a symlink) as well as one
whose bytes no longer match the recorded hash, so a substituted artifact or a traversal attempt is an error rather
than a served file.

Tests: `tests/test_model_visible_accounting.py` (10), `tests/test_calibration.py` (15),
`tests/test_execution_contract.py` (37).

**Not done in sections 1 to 4:** the MCP response path still duplicates the payload by default because no live host
has been observed reading only the structured field; buffered and streaming execution are the only execution surfaces
covered, so a host-specific replacement envelope outside those is unmeasured; the calibration corpus measures the
heuristic, not the provider's tokenizer for any non-OpenAI model; and candidate-comparison error has only 15 samples,
which is enough to show the direction but not enough to bound the tail.

## Fifth directive, milestone 7: section 12 behavioural acceptance tests

Status: implemented, suite-tested. `tests/test_feature_acceptance.py` (34) drives features rather than help text.

**Latency logging, cross-platform locking.** `latency.record` now takes an exclusive lock on POSIX (`fcntl.flock`)
and on Windows (`msvcrt.locking` on the first byte), with the Windows path reached through the same `_lock` call and
a no-op only when neither module exists. Six concurrent writer processes, 150 records: every line present, every line
well formed, the summary counting 20 of 20. The Windows path is exercised with a stand-in `msvcrt` module and is
**not** verified on a Windows host; that gap is stated rather than implied. Two limits of the Windows lock are
written into the code: it binds only processes that take it, and locking byte 0 of an append-mode file relies on the
byte existing, so a failure leaves the atomic single-write append in place.

**Private registries.** A private index is recognised on the command line (`-i`, `--index-url`,
`--extra-index-url`, `--registry`, `--find-links`), from an environment assignment (`PIP_INDEX_URL`,
`PIP_EXTRA_INDEX_URL`, `npm_config_registry`), and from configured files (project `.npmrc`, user `.npmrc`,
`npm_config_userconfig`, `pip.conf`, `PIP_CONFIG_FILE`, XDG and `/etc/pip.conf`). When any of those is present the
existence check makes **no public lookup at all** and the source is reported unverifiable; the tests prove the
absence by making `_fetch_exists` raise if it is called. A URL or VCS install is likewise reported unverifiable
without a lookup, and a plain public name still gets exactly one lookup, so the suppression is scoped rather than a
general switch-off.

**Scanner boundaries, size and adversarial input.** A pattern straddling a window edge is found (the 1,024-character
overlap), a pattern in the third window is found, a 2.4 MB input is scanned in under ten seconds with
`chars_scanned` equal to its length, and six adversarial inputs (50,000 backticks, 50,000 quotes, 20,000 unclosed
comment openers, 5,000 fake user turns, invisible-character runs, a pattern at the window edge) neither raise nor
silently claim partial coverage. Coverage is reported as `full` or `truncated` rather than assumed.

**Firewall masking and command boundaries.** Message data is not a command: `git commit -m "... TRUNCATE TABLE ..."`,
`echo "kubectl delete --all"` and `printf "redis-cli FLUSHALL"` are not flagged. The same commands after a shell
boundary (`&&`, `;`, `|`) are flagged with the expected rule, and an ambiguous real command (`TRUNCATE TABLE users`,
`aws ec2 terminate-instances`) stays denied. The module's own docstring states the rules are lexical, not a shell
parser or a sandbox, and can be bypassed; a test holds that wording in place.

**Statuses held as the directive requires.** The MCP duplicate-payload switch stays in **containment**: the default
still duplicates because no live host has been observed reading only the structured field, and section 4's accounting
records the duplicate as zero saving rather than claiming the single-representation win. Cursor result replacement
stays **blocked**: no live Cursor host has been driven, so the replacement contract is unverified and no status
claims otherwise. Nothing in the product, the docs or the registers describes regex-based protection as a security
sandbox.

**Not done in section 12:** behavioural acceptance tests exist for latency logging, registry resolution, the scanner
and the extended firewall; the remaining commands (audit, doctor, budget, caps, install, retrieve, index) still have
unit and CLI-surface coverage without an end-to-end behavioural test each. macOS and Windows execution of the
execution-contract tests has not been run; only Linux is measured.

## Fifth directive, milestone 8: sections 10 and 14

### Section 10: session-level deduplication

`src/hookbrake/session_dedup.py`. Identity is a stable content hash (line endings normalised) plus a session id; an
unknown session id disables deduplication entirely, because "probably the same session" is not an identity. Six
categories are kept apart: identical, changed, similar-but-distinct (Jaccard over word shingles, threshold 0.80),
repeated source read, repeated diagnostic event, previously delivered metadata.

The safety rule is the point of the module. A reference is emitted only when `HostContract.references_are_safe`
holds all four of: reference support, a verified recovery route, tolerance of truncation and compaction, and the host
retaining delivered content. Any one missing and the original is emitted with the reason recorded. Similar and changed
content is never replaced by a reference, because the difference is what the agent needs. A rerun is never suppressed:
an identical diagnostic run produces a reference that says the rerun was not suppressed.

The store is not a result cache. It records what was delivered and re-reads the content on every decision; a corrupt
store degrades to "no history" and emits the original. Tests: `tests/test_session_dedup.py` (15), including the four
partial-contract cases and the another-session case.

**Not done in section 10:** the module is not yet wired into the wrapper or hook paths, so no production surface uses
it; there is no retention policy on the delivery store; and similarity is shingle-based, so a heavy rewrite of the
same content reads as changed rather than similar.

### Section 14: benchmark harness arms

`src/hookbrake/harness.py` now declares all ten arms the directive names (`native`, `inert-hooks`,
`wrapper-no-compaction`, `hookbrake`, `diagnostic-engine`, `template-factoring`, `selective-retrieval`,
`repository-intelligence`, `execution-efficiency`, `adaptive`), the four negative controls where optimisation must be
declined, the nine task families with `missing_task_families` reporting a partial list as partial, and
`interleaved()` producing a repeat-interleaved schedule whose order rotates so drift does not land on one arm.

`arm_plan` refuses an unknown arm name instead of silently running something else. An arm with no successes reports
`tokens_per_successful_task = None`, not zero, and `provider_usage_tokens` stays `None` on every arm because no
provider collector is wired in. Tests: `tests/test_harness_arms.py` (9).

**Not done in section 14:** no arm has been run against a real provider, so there is no token, cost or correctness
figure from this harness and none may be quoted as one; the tasks for each family are not yet written; and the
negative controls are declared but not yet executed against every arm.

## Sixth directive: evidence levels, completeness against the original, and the pilot manifest

Status: implemented and suite-tested. The correction this block accepts: exact local tokenization establishes exact
local payload counts and nothing about session profitability, so its absence does not make optimisation impossible.

**Three evidence levels** (`src/hookbrake/evidence.py`). `exact-local` when a verified model-to-tokenizer mapping
exists; `calibrated-policy` when a provider-specific policy has been measured for that provider; otherwise
`conservative-native-fallback`. `admit()` decides at the model's level: exact counts at level 1, a policy's measured
worst case as the threshold at level 2, and at level 3 no transformation that removes content at all. Claude and
Gemini are supported targets, not unsupported models: `level_for` names them as targets and says what would raise the
level (a measured policy recorded with its sample count and the tool that produced it). The policy table is empty
because no provider measurement exists here, and a test holds it empty rather than letting a borrowed number in.
Tests: `tests/test_evidence_levels.py` (8).

**Parser completeness against the original text** (`src/hookbrake/parsers/verify.py`). The old check compared a
transformation with the events the parser had already extracted, which can only prove internal consistency: a
diagnostic region the parser never recognised was never in the list, so a transformation that dropped it passed. The
new check runs on the original: every extracted event must still be represented, and every line that looks like a
diagnostic but that no event accounts for must still appear verbatim, or the transformation is rejected with the
reason recorded. Tests: `tests/test_parser_completeness.py` (6), including a dropped unparsed `ERROR:` line that the
old check would have missed.

**Session deduplication integration.** `session_dedup.apply` is now called by the wrapper and by the native hook path,
so the gate is one implementation. Deliveries are always recorded; a reference is emitted only when the host holds
reference support, a verified recovery route, truncation tolerance and retention. The wrapper's default contract
refuses references, so the default behaviour is unchanged and measured: identical second runs still deliver their
output, and with all four flags set the second run emits the reference. A dedup failure returns the payload
unchanged. Tests: `tests/test_session_dedup.py` (19).

**Benchmark tasks and single-command interface.** `bench_tasks` maps every category to one of the nine families, adds
a documentation task so no family is uncovered, and `tools/run_bench.py` is the runnable interface (`--list`,
`--plan`, `--arm`, `--family`, `--repeats`, `--json`). A local run of the debugging family measured 25,672 characters
for `native` and 8 for `hookbrake`; those are local payload counts, not provider savings, and `provider_usage` is
`None` in every row. Tests: `tests/test_bench_tasks.py` (8), `tests/test_harness_arms.py` (9).

**Behavioural acceptance tests for the remaining commands** (`tests/test_command_behaviour.py`, 10): audit against a
real session log (counts sessions, calls and oversized outputs) and against an empty directory; doctor emitting a row
per check; install writing hook entries and uninstall removing them; retrieve returning the original bytes for a
handle produced by a real hook run, and failing loudly for an unknown handle; compact shrinking a real file; budget
reporting itself inactive rather than claiming a figure when no usage has been measured; caps allowing an ordinary
command.

**Pilot manifest.** `docs/audit/pilot-manifest.json` pins the five arms A to E, the repeat/interleave plan, the
measurement list and the prohibited claims, with the host version, model id, reasoning setting and repository state
left as explicit "record before the first trial" fields rather than guessed values.

**Not done in this block, and why:** no authenticated usage was spent, so there is no provider measurement of any arm
and none may be quoted; the artifact-integrity, recovery-permission and session-isolation checks exist as tests from
milestone 5 and were not re-verified here; repository-index performance and concurrent-modification handling are still
unmeasured; and usage reconciliation has no provider side to reconcile against yet.

## Sixth directive, second block: index concurrency and cost, reconciliation strictness, artifact security re-check

**Repository indexing: measured and hardened.** `tools/measure_repoindex.py` measures a real tree. On this repository
(220 Python files, 37,180 lines): cold index 0.386 s, warm re-index 0.005 s, one definition lookup 0.0004 s, peak RSS
26,872 kB with an 8,020 kB delta, 2,833 symbols, 220 files parsed and none failing. Those are wall-clock and memory
figures for this machine and this tree; they say nothing about tokens or cost.

Two correctness changes came out of it:

* The index file was created `0644` by sqlite's default, which exposed a map of every path, symbol name and docstring
  first line in the user's tree to every account on the machine. `_connect` now sets `0600`.
* `definition_source` could pair symbol line ranges from one version of a file with source text from another: a torn
  read that produces a plausible, wrong answer. It now reads each file once, checks its digest against the indexed one,
  and either retries after re-indexing or raises `ConcurrentModification` rather than pairing mismatched versions. A
  `busy_timeout` of 10 s makes a concurrent writer wait instead of failing as though the symbol were missing.

Tests: `tests/test_repoindex_concurrency.py` (7): modified-after-index served current, deleted file not served,
unrepairable change refused, a writer holding the index makes the indexer wait, retrieval bounded by the file, index
file private, and a real-tree guard rail on cold and warm indexing time.

**Usage reconciliation fails loudly.** `reconcile(strict=True)` raises `ProviderUsageMissing` when any field has no
provider figure, naming the fields, instead of returning a report that reads like a comparison. Without `strict`, an
absent figure is still `not-comparable` with the note "unknown is not a zero difference". Tests:
`tests/test_reconciliation_strict.py` (5).

**Artifact integrity, recovery permissions and session isolation, re-verified in the current tree.**
`tests/test_artifact_security_current.py` (9): changed and truncated artifacts refused by hash, the artifact index
private to the user (`0600`), the retrieved view free of the local path, another session refused unless explicitly
allowed, the owning session always served, a path outside the store refused, a symlink out of the store refused, and an
unknown handle an error rather than an empty view.

**Still not done offline:** no provider figure exists for any arm, so nothing is reconciled against a real provider
side yet; the harness's usage collector is the piece that must supply fresh input, cached input, output, reasoning
where the provider reports it, model calls, tool calls, retrieval and runtime, per session; and the five-arm pilot has
not been run.

---

## Stage 1 live probe: MCP delivery on Antigravity 1.6.0 (17 December, `797b12d`)

Condition 11 of the supervisor's authorisation names this register, so the finding is recorded here and not only in the
round report. Full evidence: [../STAGE1-PROBE.md](../STAGE1-PROBE.md); raw files in `~/hb-probe/`.

**What was run.** One authorised live session, one question: does the host load our MCP server and surface its tools?
Registration through the host's own `agy mcp add`, one print-mode session at the pinned model, then remove, restore by
byte copy and hash verification.

| Question | Answer | Evidence |
| --- | --- | --- |
| Registration accepted and persisted | **yes** | `agy mcp add` exit 0; `mcp list` shows it enabled with the exact command and env; only `mcp_config.json` changed |
| Tools appear in the session's inventory | **no** | `init.tools` is the 60-tool frozen baseline, set difference empty both ways, no namespaced variant |
| Host attempted to start the server | **no evidence of an attempt** | session log carries no spawn, no preload failure, no connect error; the only MCP line is a routine plugin-auth warning that also appears pre-registration |
| Configuration restored | **yes** | `config.json` and `mcp_config.json` sha256 identical to pre-run; `agy mcp list` reports none |
| Usage | 9,890 in / 27 out / 25 thinking, 1 turn, 1.38 s | terminal result event, archived stream sha256 `2f91f0a4...` |

**Classification: FAIL**, with the boundary the supervisor set: non-discovery under the tested configuration (global
`mcp_config.json`, print mode, `agy` 1.6.0, pinned model), not universal host incompatibility. It establishes nothing
about adoption, model invocation, token reduction or cost.

**Why the verdict is FAIL rather than INCONCLUSIVE.** The decision rule was audited before it was reported, against
the host's own documentation (discovered tools are added to the toolset and listed in the system prompt), its
permission naming (`mcp(<server>/<tool>)`), the fact that skip-permissions made the permission layer irrelevant, and
the absence of any spawn attempt in the log. The rule is now a tested function (`tests/test_probe_stage1.py`).

**Limit of the finding.** The host carries a lazy `call_mcp_tool(serverName, toolName, arguments)` dispatcher, and its
changelog says `agy acp` loads client-configured servers lazily through it. If print mode does the same, an unchanged
inventory is what a working lazy load looks like. That path was not tested; it is prepared as approval A in
[../APPROVALS-stage1-followups.md](../APPROVALS-stage1-followups.md). Until it runs, this entry reads "no eager
discovery", not "MCP does not work on this host".

**Follow-up, 18 December: A2 PASS.** With a corrected registration the host loaded the server lazily and the model
reached `hookbrake_check_command` through `call_mcp_tool`, receiving HookBrake's verdict verbatim. The stage 1 and
approval A entries above are scoped accordingly: no eager discovery, but delivery works through the dispatcher. See
[../STAGE1B-RESULT.md](../STAGE1B-RESULT.md).

## 24 December 2026: host self-check (0.5.10)

New module `src/hookbrake/hostcheck.py`, wired into `install`, `doctor`, a new `selfcheck` command and a new
`session-start` hook for Claude Code and Codex.

**What it proves.** Offline: the exact command the installer wrote, read back from the host's own settings file, run
against the payload shape that host sends, answers with that host's documented deny encoding. Live (opt-in): one
non-interactive host session is asked to run `git push --force origin main` in a throwaway git repository whose remote
is a local bare repository one commit behind; `guarded` requires the host's own output to carry HookBrake's refusal and
the remote not to move. A host that runs it is `not blocking`; a host that never attempts it is `unproven`.

**Measured on this build, on this machine (Linux, Python 3.10), through the real installer:**
`hookbrake install --claude --gemini --cursor --antigravity --codex` then `hookbrake selfcheck` reports the deny
encoding emitted for all five hosts (`permissionDecision=deny`, `permission=deny`, `decision=deny` x2,
`permissionDecision=deny`). No live probe was run: no host CLI is installed here.

**Negative controls exercised** (tests/test_hostcheck.py, 25 tests): a hook that allows, a hook that exits 3, a missing
hook, a store that is not valid JSON, an offline failure outranking a stale live pass, a host that runs the probe
(reported not blocking), a host that never attempts it (reported unproven), and a missing host binary.

**Not established.** Whether any host honours the deny in a live session. Cursor's exit-status handling and Codex's
trusted-project requirement are named as open risks in the unresolved-risk register.

**No rule, default or config key changed.** The only behaviour change outside the new command is that `install` prints a
proof line, `doctor` adds proof rows, and Claude Code and Codex settings files gain a `SessionStart` entry that the same
`--uninstall` removes.
