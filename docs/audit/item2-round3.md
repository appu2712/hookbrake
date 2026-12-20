# Round 3: the recovery-pointer defect, the canonical FAILED form, and the note wording

Three items from the supervisor's order, answered in order. Everything here is local: no live host has measured
anything, and no golden file was regenerated.

## 1. The recovery-pointer defect: the mechanism

The emitted view on that payload carried no pointer because the pointer was appended **conditionally**, and the
candidate was offered **unconditionally**:

```
# before
if handle:                       # candidate.py, diagnostics_candidates
    payload = payload.rstrip("\n") + "\n" + render_pointer(handle) + "\n"
    preservation = ARTIFACT
else:
    preservation = DIAGNOSTIC    # <- offered anyway, with no route back
```

`handle` is set only when the compaction actually stored an artifact (`compactor.py`: `handle = handle_for_path(
artifact_path) if artifact_path is not None else None`). So any path whose compaction ran without an artifact store -
the wrap path where `artifacts_dir` is unset, or a store that failed - produced `handle = None`. In that state the
renderer was still offered as a fact-only candidate, it was much smaller than the text it replaced, so it won
selection, and the model then saw a summary with the raw text dropped and nothing naming a way back. That is the
regression exactly: the view was smaller because it removed the ability to recover the original.

The cause, stated in one line: **the renderer's eligibility did not depend on the recovery route existing.**

### The fix

Eligibility now depends on the route, and the route is rendered in the caller's configured mode:

- `diagnostics_candidates()` computes the render first. If a render exists and there is no handle, it is **not
  offered**, and the omission is recorded like any other withheld candidate
  (`no stored original, so a render would drop the raw text with no way back`). A payload with no render at all is not
  consulted and records nothing.
- `render_pointer()` takes `pointer_mode`, `artifact_path`, `before`, `after`. In `handle` mode it names the handle and
  never a path (P01). In `path` mode - an explicit opt-in - it prints `raw log: <path>` exactly as the digest does,
  because a renderer that silently substituted a handle would be changing the user's configuration. The retrieval
  behind either is the bounded P04 window with the total reported and exact paging available.
- The pointer states the real before/after sizes, computed in two passes so the number it prints is the number the
  reader will measure.

Measured on `tests/fixtures/noisy_pytest_1fail59pass.txt` (original 5,869 chars; digest 1,230):

| View | chars | pointer tail |
| --- | --- | --- |
| render, handle mode | 681 | `[hookbrake: compacted 5,869 -> 680 chars (summary view) \| retrieve full output: hookbrake retrieve hb-80f3e2097b25 \| recover: hookbrake artifact 80f3e2097b25 (bounded window; --full for the whole text)]` |
| render, path mode | 623 | `[hookbrake: compacted 5,869 -> 622 chars (summary view) \| raw log: <artifacts>/80f3e2097b25.log \| recover: hookbrake artifact 80f3e2097b25]` |
| digest (unchanged) | 1,230 | `[hookbrake: compacted 5,869 -> 1,230 chars (-79.0%) \| retrieve full output: ... \| recover: ...]` |

The independent verifier already refused a pointer with no artifact behind it (`pointer without an artifact`); it now
cannot be reached, because such a candidate is never offered. Both behaviours are pinned:
`test_a_handle_with_no_stored_artifact_is_not_a_recovery_route` and
`test_without_a_stored_original_the_renderer_is_not_offered_and_the_reason_is_recorded`.

## 2. The canonical FAILED form

`render()` now ends with the canonical lines, so `tools grep -E '^FAILED'` finds what it always found:

```
FAILED (canonical form, for grep):
FAILED tests/test_blueprints.py::test_empty_name_not_allowed
FAILED test_empty_name_not_allowed
```

The identities are the parser's, unchanged; only the line form is canonical. A render with more than
`MAX_FAILED_LINES = 50` distinct failing identities ends with `FAILED ... and N more, listed in the view above` rather
than dropping them silently.

One cosmetic duplication to record, not fixed here: the parser emits two events for this failure, one qualified by file
and one bare, so both identities appear. Deduplicating a bare identity that is a suffix of a qualified one would be
safe here, but it could hide a distinct same-named test in another file, so the duplicate stays and the fact stays
visible.

The assertions that grep for `FAILED` were **not** re-expressed. The output changed; the assertion stands as written.

## 3. Note wording and the golden files: the smallest change, per row

The `hookbrake: compacted` marker was restored **in the product** rather than in the tests, so the rows that pin that
vocabulary stand as written. Per row, from the group table in `item2-switch-review.md`:

| Row group | Before (render's note) | After (render's note) | Change made | Test/golden action |
| --- | --- | --- | --- | --- |
| Vocabulary: `hookbrake: compacted` marker (3 rows) | `[hookbrake: this view is a summary \| retrieve full output: ...` | `[hookbrake: compacted 5,869 -> 680 chars (summary view) \| retrieve full output: ...` | one format string in `render_pointer` | **none** - the assertion stands as written |
| Vocabulary: `FAILED <id>` line form (3 rows) | ids named only inside the share lines | `FAILED <identity>` lines appended by `render()` | `_failed_lines()` | **none** - the assertion stands as written |
| Golden files (2 rows) | wrap stdout = digest + banner | wrap stdout = render + pointer (+ banner question below) | follows from the two rows above | **open decision** - see below |
| Recovery pointer missing (1 row) | no pointer in the emitted view | not offered without a route; pointer present when one exists | eligibility depends on the route | **none** - the row's assertion stands |

### The golden decision, stated so it can be answered

The two wrap goldens (`golden_wrap_stdout_handlemode.txt`, `golden_compact_manyfail_handlemode.txt`) pin the wrap
path's stdout, which today is the digest. Switching the wrap path to the verified candidate list replaces that digest
with the render, which is smaller and carries the same route: about 1,910 characters smaller on the wrap fixture, and
the render is byte-for-byte recoverable through the artifact.

Two questions have to be answered before those goldens move, and neither is a test fix:

1. **Does the render replace the digest on the wrap path at all?** If yes, the golden is regenerated once, with this
   table as its review, and the diff is the render plus pointer in place of the digest.
2. **Does the retrieve banner still have a job?** The banner exists because "the footer line at the end of a long
   output is easy to miss". A render carries the route in its own last line and is short enough to read whole, so the
   banner may be redundant there - but that is a product decision, and the banner is currently asserted to be the
   first line on the wrap path.

Until both are answered the wrap path stays withdrawn: it is not switched, its goldens are not touched, and the hook
path - where every row is green and defended - is what ships.

## Suite

`1759 passed, 2 skipped, 5357 subtests passed` on the hook path with all of the above in place. Four rows in
`tests/test_diagnostics_candidates.py` were rewritten because the contract changed (a render without a route is no
longer offered, so those rows had to supply a real stored artifact to exercise the renderer at all); the rewrite is
recorded above rather than applied as a bulk update. No golden file was regenerated.

## 4. The wrap switch, and the golden that moved

Supervisor decisions taken as given: (a) the render competes on the wrap path under the same coverage gate and the same
eligibility rule, so it can never win without a route back; (b) the banner belongs to the digest view, and where the
render is the view its own last line is the route, so the route is asserted once on whichever view is emitted.

### What the wiring does

- Buffered wrap path: the verified event renderer is **offered** to the same independent verifier as the digest, with
  the compaction's artifact path and handle and the user's configured pointer mode. It is not appended after the
  decision; it is one candidate among several.
- Streamed tail path: offered on the same terms, but only when there is no mandatory prefix. A redirect marker is
  information the model could not otherwise see, so a candidate without it is not comparable to the baseline.
- Rerun-delta runs: not offered. The delta says what changed since the last run, and a view without it would drop that.
- Pointer shape: the marker ends with the artifact id in the digest's own shape, so a reader, a parser and an existing
  test see the route they already know. The path mode ends with `raw log: <path>]`, exactly where the digest's footer
  puts it. The render payload carries no trailing newline; the route ends the view.

### Two losses found while wiring, fixed rather than accepted

Both are the same class as the canonical FAILED form: an anchor a reader or a grep reaches for, dropped because the
parser never extracted it.

| Lost in the first wired version | Why it was lost | Fix |
| --- | --- | --- |
| `E       Failed: DID NOT RAISE <class 'ValueError'>` | the render carries `e=- a=-`; pytest's `E   ` lines are the detail form | `_detail_lines()` copies every distinct `E   ` line from the original verbatim, no cap |
| `tests/test_blueprints.py:260: Failed` | `at=-`: the extractor found no location, so the view dropped the one line a reader opens | `_location_lines()` copies the original's `file:line: status` lines verbatim |
| `1 failed, 59 passed in 0.36s` | the head counts events, which are failures only, so "did the rest pass" was unanswerable | `_summary_lines()` copies the original's outcome tally verbatim |

None of the three is reconstructed from the event fields, which would be inventing text; all three are copied from the
original unchanged. All three carry no cap, for the same reason as the FAILED block: a cap makes the anchor disappear
for whatever fell past it, and the size bound is enforced where it belongs, since a render that is not smaller than the
text it replaces is never offered.

### The golden, before and after

The wrap stdout golden is one view pinned in two pointer modes. Both files are regenerated from that one reviewed
change; no other golden is touched.

| Golden | Before | After |
| --- | --- | --- |
| `golden_wrap_stdout_handlemode.txt` | 1,230 chars: digest, `-79.0%` marker | 932 chars: render, canonical FAILED block, E line, failure location, outcome tally, `(summary view)` marker with `hookbrake retrieve hb-80f3e2097b25` and `recover: hookbrake artifact 80f3e2097b25` |
| `golden_wrap_stdout_pathmode.txt` | 1,234 chars: digest, `-78.3%` marker | 920 chars: same view, marker ends `recover: hookbrake artifact 80f3e2097b25 \| raw log: {HBHOME}/artifacts/80f3e2097b25.log]` |

Before (both modes), the last lines were the pytest tail plus the digest marker:

```
FAILED tests/test_blueprints.py::test_empty_name_not_allowed - Failed: DID NO...
========================= 1 failed, 59 passed in 0.36s =========================
[hookbrake: compacted 5,869 -> 1,230 chars (-79.0%) | retrieve full output: hookbrake retrieve hb-80f3e2097b25 | recover: hookbrake artifact 80f3e2097b25]
```

After (handle mode), whole file:

```
[hookbrake diagnostics] 3 events (3 fail)
[hbdiag] fail pytest id=tests/test_blueprints.py::test_empty_name_not_allowed e=- a=- at=- |
[hbdiag] fail pytest id=test_empty_name_not_allowed e=- a=- at=- | with pytest.raises(ValueError):
[hbdiag] fail pytest id=tests/test_blueprints.py::test_empty_name_not_allowed e=- a=- at=- | Failed: DID NO...

FAILED (canonical form, for grep):
FAILED tests/test_blueprints.py::test_empty_name_not_allowed
FAILED test_empty_name_not_allowed

E lines (verbatim, for grep):
E       Failed: DID NOT RAISE <class 'ValueError'>

failure locations (verbatim, from the original):
tests/test_blueprints.py:260: Failed

outcome tally (verbatim, from the original):
========================= 1 failed, 59 passed in 0.36s =========================
[hookbrake: compacted 5,869 -> 932 chars (summary view) | retrieve full output: hookbrake retrieve hb-80f3e2097b25 | recover: hookbrake artifact 80f3e2097b25]
```

The path-mode file is the same view with `| recover: hookbrake artifact 80f3e2097b25 | raw log:
{HBBHOME}/artifacts/80f3e2097b25.log]` as its last line, and no path anywhere in handle mode.

### Rows that changed with the wiring

| Row | What it now asserts | Why |
| --- | --- | --- |
| `test_wrap_retrieve_banner::test_the_route_appears_once_on_whichever_view_is_emitted` | the emitted view names the route exactly once: banner first line in the digest view, render's last line in the render view, never both | the supervisor's decision (b); the old row pinned the banner as first line on a payload where the render is now the view |
| `test_diagnostics_candidates::test_the_pointer_is_a_handle_and_never_a_path` | the pointer names the handle, no filesystem path, and does not require the `--full` phrase | the marker now ends in the digest's own shape; `--full` is a capability of the command, not pointer text |
| `test_diagnostics_candidates::test_the_pointer_carries_the_bounded_window_and_exact_paging` | the payload ends with `artifact <id>]`, the digest's marker shape | same |

## Suite

`1759 passed, 2 skipped, 5357 subtests passed` with the wrap path wired and both wrap goldens regenerated. No other
golden file changed.
