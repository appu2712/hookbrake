# Regression-test register

One row per finding that has a test. `before` is the commit where the test was first run and failed; `after` is
the commit where it passes. The finding text and status live in `implementation-register.md`; this file only maps
finding to test to command.

Commands run from the repository root with `PYTHONPATH=src`:

```
python -m pytest tests/test_phase_a.py -q      # phase A findings
python -m pytest tests/test_phase_b.py -q      # phase B findings
python -m pytest -q                            # full suite
```

The audit repro suite (`tests/findings/test_findings.py` in the audit workspace, not shipped in the repo) is the
before-evidence for every finding: it asserted the defective behaviour and passed at `df5e974`. A finding is
`FIXED_TESTED` when that repro test now fails (defect gone) *and* the named regression test passes.

## Phase A (commit `e2cd3af`)

| Finding | Regression test | Before | After |
| --- | --- | --- | --- |
| B1 wrapper accounting | `tests/test_phase_a.py::test_phase_a_recorded_chars_saved_equals_the_payload_the_model_got` | `df5e974` fail | `e2cd3af` pass |
| B2 prefetch default | `tests/test_phase_a.py::test_phase_a_prefetch_is_off_by_default` | `df5e974` fail | `e2cd3af` pass |
| C1 caps mask | `tests/test_phase_a.py::test_phase_a_caps_evaluates_every_limit_before_deciding` | `df5e974` fail | `e2cd3af` pass |
| C2 caps rounding | `tests/test_phase_a.py::test_phase_a_caps_warning_rounds_up` | `df5e974` fail | `e2cd3af` pass |
| C3 package privacy | `tests/test_phase_a.py::test_phase_a_package_check_never_queries_public_registry_for_a_private_index` | `df5e974` fail | `e2cd3af` pass |
| C4 mcp probe | `tests/test_phase_a.py::test_phase_a_mcp_probe_requires_explicit_trust` | `df5e974` fail | `e2cd3af` pass |
| C5 action log | `tests/test_phase_a.py::test_phase_a_rotate_refuses_a_corrupted_chain` | `df5e974` fail | `e2cd3af` pass |
| C6 feature error | `tests/test_phase_a.py::test_phase_a_feature_error_does_not_print_exception_text` | `df5e974` fail | `e2cd3af` pass |
| C12 JSON middle item | `tests/test_phase_a.py::test_phase_a_shapes_json_never_drops_items` | `df5e974` fail | `e2cd3af` pass |
| C13 duplicate keys | `tests/test_phase_a.py::test_phase_a_shapes_json_refuses_duplicate_keys_and_nonfinite` | `df5e974` fail | `e2cd3af` pass |
| C14 non-finite JSON | same test as C13 | `df5e974` fail | `e2cd3af` pass |
| C15 table rows | `tests/test_phase_a.py::test_phase_a_shapes_table_never_drops_rows` | `df5e974` fail | `e2cd3af` pass |

All 11 phase A tests failed at `df5e974` in one run (`11 failed`) and all pass at `e2cd3af`.

## Phase B (commit `c16e72d`)

| Finding | Regression test | Before | After |
| --- | --- | --- | --- |
| A1 one-token floor | `tests/test_phase_b.py::test_a1_one_character_shrink_is_not_a_saving` | repro `test_A1_profit_gate_claims_saving_for_one_char` at `df5e974` | `c16e72d` pass |
| A2 clamped cost ratio | `tests/test_phase_b.py::test_a2_cost_ratio_is_clamped_at_zero` | repro `test_A2_profit_cost_ratio_goes_negative` | `c16e72d` pass |
| A3 invalid input | `tests/test_phase_b.py::test_a3_invalid_input_refuses_to_compact` (5 cases) | repro `test_A3_profit_accepts_invalid_inputs` | `c16e72d` pass |
| A4 renamed bar | `tests/test_phase_b.py::test_a4_config_renamed_with_migration`, `test_a4_legacy_keyword_still_means_the_same_thing` | repro `test_A4_profit_min_saving_pct_is_a_max_cost_ratio` | `c16e72d` pass |
| A5 interval | `tests/test_phase_b.py::test_a5_estimate_is_an_interval_and_says_how_it_was_made`, `test_a5_cross_class_comparison_is_conservative` | repro `test_A5_token_estimate_is_not_a_bound` | `c16e72d` pass |
| A6 unknown usage | `tests/test_phase_b.py::test_a6_missing_claude_input_stays_unknown`, `test_a6_incomplete_usage_is_not_priced`, `test_a6_usage_schema_rejects_zero_for_unknown` | repro `test_A6_claude_input_usage_reported_as_zero` | `c16e72d` pass |
| A7 identity | `tests/test_phase_b.py::test_a7_same_named_projects_stay_separate` | repro `test_A7_project_report_merges_same_named_projects` | `c16e72d` pass |
| A8 cache | `tests/test_phase_b.py::test_a8_future_stamped_cache_is_ignored`, `test_a8_cache_from_another_parser_version_is_ignored`, `test_a8_partial_coverage_warns_instead_of_blocking` | repro `test_A8_budget_cache_trusts_future_timestamp` | `c16e72d` pass |

## Findings still without a regression test in the repo

The 13 `REPRODUCED` findings (B3-B6, C7-C11, C16, C18, C19, D1) have repro tests only, in the audit workspace
suite. They are the next phases' work; when each is fixed, its regression test lands in `tests/` and a row is
added here.

## Test changes made to existing files

| Commit | Test | Why |
| --- | --- | --- |
| `e2cd3af` | `tests/test_retrieval_and_shapes.py::test_json_stays_valid_and_keeps_keys` → `test_json_is_whitespace_only_and_keeps_every_item` | the old test asserted item elision, which phase A removed; the new one asserts `parsed == original` and all 300 items |
| `e2cd3af` | `tests/test_retrieval_and_shapes.py::test_table_elides_middle_rows` → `test_table_is_never_row_elided` | same, for row elision |
| `e2cd3af` | `tests/test_new_features.py` (mcp-cost `--probe`) | the probe path now requires `--trust-config`, so the test passes it |
| `c16e72d` | `tests/test_budgets.py::test_scan_cache_reused`, `test_stale_cache_rescanned`, `test_hook_path_budget_deny` | budget totals are keyed by canonical identity and carry coverage; the assertions are stricter, not weaker |
