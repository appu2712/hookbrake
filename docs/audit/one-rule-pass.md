# One rule, one place: the four duplicate-logic repairs

The survey (`docs/audit/duplicate-logic-survey.md`) listed four pairs. This pass fixes all four, with a test each that
fails if the pair comes apart again (`tests/test_one_rule.py`).

## 1. The location rule is now per place

`coverage.extraction_coverage` counted places in bulk: it failed only when **none** survived. A render keeping five of
seven places passed while two went missing. It now compares place by place, with the same disclosure escape the value
rule has, through one shared `_omission_disclosed` helper so no future rule grows a private spelling of it.

Three defects came out of making it per place, all of them found by calibration rather than by reading the code:

- **A frame could not match its own original.** `_traceback_frames` returns `path:12`, but a traceback writes
  `File "path", line 12`. Under the bulk rule that never mattered. `_place_carried` now compares the path and the line,
  not one spelling of them.
- **A passing test's id is not a place.** `_LOCATION` matches `path::test_id`, so a one-failure log with 59 passing
  tests carried 59 "locations" in progress lines. Per place, that refused every sane render on
  `noisy_pytest_1fail59pass.txt`. Progress lines are now excluded from places.
- **The renderer printed one failure twice and the other once.** The pytest parser reads the header line before the
  summary line, so the first failure rendered `id=test_alpha` and the second `id=tests/test_mod.py::test_gamma`.
  `diagnostics.qualify_identities` now gives every event the qualified id its own text carries, and the comparison
  qualifies each side from its own bytes, so a candidate that drops the path cannot be credited with it.
  Net effect on the pinned goldens: one duplicate `FAILED <short id>` line gone, one id qualified, 932 -> 923 chars.

Two goldens were regenerated (`golden_wrap_stdout_handlemode.txt`, `golden_wrap_stdout_pathmode.txt`); the diff is the
change above and nothing else.

## 2. One CHARS_PER_TOKEN

Five definitions existed: `profit.py` (4.0), `mcpcost.py` (4), `harness.py` (4.0), `ledger.py` (4), `ceiling.py` (4).
History over every commit that ever touched the constant shows no other value: it was always 4. What differed was the
rounding - floor in `ledger`, ceiling in `mcpcost`, float in the other three. **No reported figure was computed with a
wrong divisor**, and every document that cites a saving cites characters, so no published claim needs correcting. The
risk was a sixth module picking a different divisor later.

Now: `units.py` holds the constant and three named helpers (`tokens_estimate`, `tokens_floor`, `tokens_ceil`); the five
modules import it; `test_one_constant` fails if a second definition appears anywhere in the package.

## 3. One shape list

`completeness.SHAPES` (13 classes) was a second list beside the loss definition. It now lives in `coverage` and
`completeness` imports it - `test_completeness_and_coverage_share_one_shape_list` asserts the two names are the same
object. The seven classes only completeness held (bracketed, msbuild, jvm frame, kotlin, ruby, arrow span, make) now
contribute places to the shared definition through `_shape_locations`, so a payload that drops a jvm frame or a make
target is lossy by one list instead of clean by one and lossy by the other. Nothing completeness held was dropped.

## 4. One handle rule

`retrieval.resolve` accepted `hb-<hex>`, `<hex>` and `hb-<hex>.log`; `artifacts.meta` matched the stored string exactly.
So a handle could name a file for reading and no artifact for indexing. `retrieval.canonical_handle` is now the single
spelling rule, and `artifacts` resolves through it, trying the older spellings afterwards so existing rows still
resolve - legacy spellings as data, not as a second rule. `test_the_reader_and_the_index_agree_on_which_file_a_handle_names`
covers five spellings.

## Consequence, stated plainly

A stricter rule refuses more. On cohort 7 the controller now declines on all four files and the total equals native:
6,825 characters, zero saving, zero unsafe emissions. That is the correct behaviour for a payload that drops places,
and it is not a win. Which of the four refusals are "the payload drops a place" and which are "the payload cannot state
its count" is not yet established per file; that diagnosis comes before cohort 8.

## Cohort 8

Scored once under this rule (`p11-holdout8-result.md`). All four files decline; total equals native. The gate refuses
every candidate the controller builds, and `diagnostics-indexed` - which clears the gate on three of the four - is never
built. The scoring script's separate loss list is gone; it now asks the definition, and on the three disputed lines the
old checker was right about one (a dropped traceback frame) and too strict about two (whole-line matching on FAILED
lines whose identity and reason were both carried).

## Suite

2,364 passed, 3 skipped, 5,359 subtests, 0 failed, run in ten chunks with `-m "not timing"`; the four timing tests
(`test_keyword_at_end_is_fast`, `test_strict_is_fast_on_keyword_free_text`, `test_huge_input_is_bounded`, and the
escaped-JSON runtime test) passed serially in 4.7s. They measure elapsed time, so `tests/conftest.py` marks them
`timing` and a parallel run deselects them rather than letting a load-induced pass or failure be read as a property of
the code.
