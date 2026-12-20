# P05: how far the cohort-5 failure class reaches, and whether a released user is affected

Follow-up to `p11-holdout5-result.md`, 18 December 2026. Offline only: local characters, no provider tokens, no live
host.

## Is the defect in a released version?

**No. Nothing on PyPI drops compiler errors through this path.**

| Item | Value |
| --- | --- |
| Latest release on PyPI | **0.5.1** (`pypi.org/pypi/hookbrake/json`, checked 18 Dec 2026) |
| Version in this tree | 0.5.3, unreleased; no git tags exist |
| `coverage.py` in 0.5.1 | **absent**: the release has no preservation gate at all |
| 0.5.1 `compact_output` on cohort 5's `go_test_failures.txt` | returns the input **unchanged**: 3,222 chars in, 3,222 out, **45 of 45** build diagnostics kept |

So a user on the released version is not losing their own compiler errors to this defect: the released compactor
declines that file entirely. The defect existed only in unreleased work, where a new diagnostics renderer produced a
417-character payload and the new gate failed to notice that 45 errors had gone. Both halves of that are now fixed in
the tree.

One honest qualifier: because 0.5.1 has no gate, it cannot *guarantee* preservation on any shape. It simply does not
compact this one. "Not affected by this defect" is not the same as "protected".

## How far the class reaches

The class is: a render drops an actionable fact the original carried, and nothing notices because the extractor never
saw it either. Cohort 5 caught it on Go build diagnostics. The same probe now runs against every shape that carries a
location or a comparison, and each has a test that feeds a payload dropping it.

| Shape | Example | Refused when dropped? |
| --- | --- | --- |
| Go build diagnostic | `./pkg12/util.go:3:2: unused variable x12` | yes (was the cohort-5 failure) |
| Rust two-line error | ` --> src/main.rs:3:5` after `error[E0308]` | yes, via the generic `path:line` location |
| Python traceback frame | `File "app/main.py", line 42, in handle` | **no before this change; yes now** |
| Parenthesised diagnostic (tsc, eslint, MSVC) | `src/a.ts(3,5): error TS2304: Cannot find name "foo".` | **no before; yes now** |
| Unified-diff hunk | `@@ -1,3 +1,3 @@` | **no before; yes now** |
| Assertion value | `E assert 41 == 42` | **no before; yes now** |

The three additions are in `coverage.py`: `_TRACEBACK_FRAME`, `_PAREN_LOCATION`, `_HUNK`, plus `_diagnostic_path()` so
a diagnostic's path is read from whichever form matched. Each is read **from the original's own text**, never from a
parser's view of it, which is the whole point of the gate.

A render passes a shape if it carries the fact, names its location, or states the omission ("N diff hunks left out",
"N facts left out"). A silent drop is refused. Seven new tests in `tests/test_extraction_coverage.py` cover dropped and
carried forms for tracebacks, parenthesised diagnostics and diffs, plus the stated-omission path.

## The value hole, closed in the same pass

The gate used to treat an assertion value as accounted for only when the render showed a placeholder slot, so a render
that dropped the value with no placeholder at all passed:

    extraction_coverage("E       assert 41 == 42\n", "[hookbrake] 1 event\n")  ->  ok=True   (before)

The rule is now: a value is accounted for when the render carries its literals, or states how many facts it left out,
or declares itself an index with a way back. The literals are read from the value line itself - both operands of a
comparison, or the longest word of a message - so `assert 41 == 42` needs both 41 and 42. A placeholder standing in for
a value the render does not otherwise show is still a loss, which is the defect the gate was built for.

    extraction_coverage("E       assert 41 == 42\n", "[hookbrake] 1 event\n")                 ->  refused  (after)
    extraction_coverage("E       assert 41 == 42\n", "[hookbrake] 1 fact left out\n")          ->  passes
    extraction_coverage("E       assert 41 == 42\n", "e=42 a=41 | assert 41 == 42\n")           ->  passes

The calibration that mattered: the shipped candidates must still pass their own gate. A test now feeds all three real
candidates from `diagnostics.candidates()` for a pytest failure through the gate and requires each to be accepted - the
`native` payload, the `diagnostics-indexed` index, and the `diagnostics-events` render whose slots read `e=- a=-` while
the verbatim `E       assert 41 == 42` line is still shown. Without that test the stricter rule would have refused a
correct render, which is the failure mode a preservation rule has to avoid: refusing everything is also wrong.

## Suite

Through the harness at this commit: **2,334 passed, 3 skipped, 5,359 subtests, 0 failed**, 10 chunks, resolved package
path stamped in every chunk log. The 30 extra passing tests are the coverage additions and the earlier probe tests.
