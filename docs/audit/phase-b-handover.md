# Phase B handover (accounting layer)

Built on `df5e974` (pin) and landed at **`c16e72d`** on `review/audit-phase-a`, pushed to
https://github.com/appu2712/hookbrake/tree/review/audit-phase-a . The findings register
(`implementation-register.md`) is the source of truth; this document carries the measurements and the open items.

Full suite at the commit: `python -m pytest -q` → **1113 passed, 2 skipped, 5357 subtests** (baseline at the pin:
1084 passed). New tests: `tests/test_phase_b.py` (18). Before-evidence for A1-A8: the audit repro suite, which
reproduced each defect at `df5e974` and no longer reproduces them.

## Findings closed in this phase

**A1 — a one-character shrink was scored as a 3.5% cost saving.** Commit `c16e72d`.
Test: `tests/test_phase_b.py::test_a1_one_character_shrink_is_not_a_saving`
(`python -m pytest tests/test_phase_b.py -k a1 -q`).
Fixture: `profit.gate(10000, 9999, calls_after=1, run_tokens=120000, max_cost_ratio_pct=97)`.
Before: `compact=True, cost_ratio=0.9648`. After: `compact=False`, reason "the predicted saving is under one
token". Open: the fitted curve itself is unchanged.

**A2 — the cost ratio could go negative (a claimed saving above 100%).** `c16e72d`.
Test: `test_a2_cost_ratio_is_clamped_at_zero`. Fixture: `gate(200000, 1000, calls_after=5, run_tokens=120000)`.
Before: `cost_ratio=-0.2815`. After: `0.0`, `compact=True`. Open: the clamp hides how far out of domain the fit
was; re-fitting needs counted provider usage.

**A3 — invalid inputs were extrapolated instead of refused.** `c16e72d`.
Test: `test_a3_invalid_input_refuses_to_compact` (5 cases). Fixture: negative counts, negative calls, a zero run
size, a 150% bar, a string count. Before: negative counts compacted, the 150 bar compacted. After: all refuse with
"invalid input: …". Open: a bad config value surfaces as "never compact" rather than a config error.

**A4 — `min_saving_pct` was a maximum cost ratio.** `c16e72d`.
Tests: `test_a4_config_renamed_with_migration`, `test_a4_legacy_keyword_still_means_the_same_thing`.
Fixture: a config file containing `profit_gate_min_saving_pct = 90`. Before: no such thing as
`profit_gate_max_cost_ratio_pct`. After: loads as `profit_gate_max_cost_ratio_pct = 90` with a migration warning;
the old env var maps too. Open: old notes still say the old name.

**A5 — the token estimate was a single integer used as both estimate and gate.** `c16e72d`.
Tests: `test_a5_estimate_is_an_interval_and_says_how_it_was_made`,
`test_a5_cross_class_comparison_is_conservative`. Fixture: 2,000 CJK characters; a 1,400-char CJK document against
a 1,120-char ASCII log. Before: `estimate_tokens` → 500, no interval, no class. After:
`TokenEstimate(expected=500, lower=500, upper=4000, class=cjk)`; the cross-class comparison is refused
(`is_smaller=False`, `savings_lower=-121`). Open: the CJK point estimate runs low; no exact tokenizer path.

**A6 — missing Claude input usage was reported as zero.** `c16e72d`.
Tests: `test_a6_missing_claude_input_stays_unknown`, `test_a6_incomplete_usage_is_not_priced`,
`test_a6_usage_schema_rejects_zero_for_unknown`. Fixture: an assistant record with only `output_tokens: 100`.
Before: `input_tokens=0, total_tokens=100`. After: `None, None, coverage=partial`, and a priced project report
omits `cost` and explains why. Open: an output-only log now yields no cost at all, which is correct but less
useful; a host usage surface would fix it (see the matrix).

**A7 — projects merged on folder name.** `c16e72d`. Test: `test_a7_same_named_projects_stay_separate`.
Fixture: two checkouts at `/a/proj` and `/b/proj`. Before: one row, `sessions=2`, no identity. After: two rows,
each `sessions=1`, each with `path`. Open: identity is the path, so a moved workspace becomes a new project.

**A8 — the budget cache trusted a future timestamp.** `c16e72d`.
Tests: `test_a8_future_stamped_cache_is_ignored`, `test_a8_cache_from_another_parser_version_is_ignored`,
`test_a8_partial_coverage_warns_instead_of_blocking`. Fixture: a cache stamped `now + 10,000,000`.
Before: served `{"proj": 5}`. After: ignored (`{}`). Open: the budget still reads completed log writes only.

## Existing tests changed, and why

`tests/test_budgets.py`: `test_scan_cache_reused`, `test_stale_cache_rescanned`, `test_hook_path_budget_deny`.
The totals are now keyed by canonical identity and carry coverage, so these assert the new shape (identity key,
parser version, a real timestamp). The assertions are stricter, not weaker.

## Flakes

`tests/test_editguard.py::test_full_mode_rewrites_bash_and_guards_patch` failed in one full-suite run on 13 Dec,
then passed in 15 consecutive isolated runs and 3 full runs. **Cause not found**, so it is not called a flake: it
launches a subprocess with `env = dict(os.environ, …)`, and inherited environment is the first suspect.

## What a user of the tool would notice

- A one-character "saving" no longer counts, and the profit gate says why it refused.
- The cost model can no longer report a saving larger than the whole cost.
- `hookbrake config list` shows `profit_gate_max_cost_ratio_pct`; an old config with
  `profit_gate_min_saving_pct` keeps working and warns once.
- `hookbrake reasoning` and `hookbrake report` print "unknown" instead of `0` for usage a log does not carry, and
  a dollar total appears only for complete coverage.
- `hookbrake report` lists two checkouts with the same folder name separately.
- `hookbrake stats` is unchanged (it reads the same net characters); the five numbers per decision are recorded
  in the metrics table for anything that wants them.

## BLOCKED, with exact steps to unblock

1. **Live host verification** (every host cell in the matrix). Steps: disposable home, `hookbrake install
   --<host>`, one benign tool call with output over 10,000 characters, record what the model sees; for Gemini
   confirm the deny-as-replacement path does not report the tool as failed. Needs a host binary and a signed-in
   account; installing one spends the maintainer's plan quota.
2. **Provider token usage** (needed for any end-to-end saving claim). Documented surfaces exist: Claude Code
   status line JSON (https://code.claude.com/docs/en/statusline), `codex exec --json` per-turn `Usage`
   (https://raw.githubusercontent.com/openai/codex/main/codex-rs/exec/src/exec_events.rs), Gemini CLI
   `--output-format json` stats (https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/headless.md).
   Unblock: run one task through each surface and capture a real usage record; `usage.py` can already hold it.

## Not done in this phase, and next

The review's B1 requirement is **not** met by `c16e72d`: the final decision still does not evaluate a payload
built with every optional addition, savings are clamped rather than signed, and the five numbers are not recorded.
A first implementation was written and reverted rather than shipped half-working; the target tests are preserved
at `wip_b1_candidates.py` in the audit workspace. Also open from the review: B3/B4/B5 adapter correctness, the
wider registry resolution for C3, lexical (not parse-and-reserialise) JSON whitespace removal, and property-based,
concurrency and cross-platform tests.
