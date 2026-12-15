# Item 2 switch review: what moved, and what was accepted

The hook path is switched. The wrap path is not, and this document says why for each.

## The hook path (the one a host actually uses) — switched

With `post_tool_candidates` + `select` on the hook path, two tests moved. Both were reviewed and accepted:

| Test | Before | After | Verdict |
| --- | --- | --- | --- |
| `test_feature_matrix::test_baseline_with_no_feature_on` | asserted the literal `hookbrake: compacted` note | the fact-verified renderer won, so the note reads `this view is a summary ...` | **accepted**: the assertion was re-expressed as the contract (a partial-view note *and* a recovery route must be present, in either mechanism's wording), not deleted |
| `test_feature_matrix::test_every_feature_on_at_once` | same literal marker | same, plus the renderer winning | **accepted**, same reason |

Both were the same defect in the test: it pinned one mechanism's vocabulary rather than the promise. The replacement is
stricter in one direction - it now also requires a recovery route in the emitted payload - and mechanism-neutral.

Everything else on the hook path was already green: the artifact roundtrip, the decisive-line tests, the retrieve banner,
the marker goldens and the profit gate all pass with the switch in place.

## The wrap path — NOT switched

Fifteen tests still move on the wrap path: the digest-size-floor family, the two wrap goldens, the artifact retrieval
group, rerun delta, profit gate and wrap recovery. Those are the wrap path's own pinned contracts, and each one needs its
own before/after row before it is accepted. That review is the next piece of work, and until it is done the wrap path
keeps its previous behaviour - which is the safe state, because the hook path is what a host invokes.

## What the switch delivers, measured

From `docs/audit/item2-payload-table.md`, on the payloads the hook path sees:

- pytest-family logs: 1,230 -> 542, 15,326 -> 2,982, 3,912 -> 354 characters, with the same recovery route.
- gcc-family logs: the digest wins (4,297 against 23,913), so nothing changes there.

That is the controller argument in one line: neither mechanism is the general answer, and the selector picks per payload
with both verified.

## Stop: the wrap-path review found a reason the table does not explain

Reviewing the wrap-path rows turned up something the payload table could not have shown, and it applies to the hook path
too. The renderer's output on these payloads reads:

```
[hbdiag] fail pytest id=tests/test_x.py::test_0 e=- a=- at=-
```

The identity survives; the **expected and actual values and the location are `-`**. The fact-level verifier passes that
candidate because it checks the facts the parser extracted, and on these payloads the parser extracted no expected/actual
pair - so there was nothing for the verifier to lose. The digest, on the same payload, keeps the `E assert ...` lines with
their values.

That is exactly the case the instruction names: a row changing for a reason the table does not explain. The table measured
size and recovery, not extraction coverage, so "safe: smaller, same recovery" was true and insufficient.

Consequences, applied now:

1. The wrap path is not switched, and neither is the hook path. The hook switch landed one commit earlier on the strength
   of the same table; the same weakness applies to it, so it is withdrawn until the check below exists. Withdrawing it is
   the honest state, not a regression: the payloads where it was measured are the ones the check will confirm.
2. The missing check, and the next piece of work: a candidate whose render shows an empty expected/actual or location
   where the original carried one must be rejected, and the digest or the original must stand. That is an extraction-
   coverage gate on the renderer, not a change to the verifier's definition of a fact.
3. The payload table gains a column for extraction coverage once that gate exists, because a row without it can be
   smaller and still be less.

What is unchanged: the renderer candidate, its handle-only pointer, the table, and the behavioural tests. What is
withdrawn: the switch on both paths.

## The extraction-coverage gate (built)

`src/hookbrake/coverage.py`, 12 behavioural assertions in `tests/test_extraction_coverage.py`. Its rule: a render that
shows an empty or placeholder value where the original carried a real one is rejected, and the digest or the original
stands. It reads the original's own text - `E assert ...` lines, `expected:`/`actual:`, `Error:`/`FAIL:` - and the
locations (`file:line`, `file::test`), not the parser's extraction, which is why it catches the case the fact check
cannot. It is kept out of `invariants` on purpose: what counts as a fact is unchanged.

It is silent when there is nothing to defend. A payload with no assertion value and no location passes and says
"nothing is at stake"; a timeout log whose parser legitimately extracts no pair passes. That negative case has its own
test, because a gate that rejects on principle would withhold the renderer from the payloads it handles best.

The table now carries the coverage column, and every row reads "kept":

| Payload | Original | Before | After | Coverage | Verdict |
| --- | --- | --- | --- | --- | --- |
| noisy_pytest_1fail59pass | 5,869 | 1,230 | 528 | kept | safe: smaller, same recovery |
| noisy_pytest_40fail | 20,074 | 15,326 | 2,968 | kept | safe: smaller, same recovery |
| long_traceback | 17,481 | 3,912 | 340 | kept | safe: smaller, same recovery |
| build_gcc_errors | 31,368 | 4,297 | 23,899 | kept | digest wins |
| build_gcc_interleaved | 31,420 | 4,297 | 23,899 | kept | digest wins |

The gate is not a licence to switch: the switches stay withdrawn until the wrap-path rows are re-reviewed against this
column, which is the next piece of work.

## Round 2: the hook path is switched; the wrap path stays withdrawn, with reasons

### Hook path - switched and green

With the coverage gate in place, the hook path runs the verified candidate list and the suite is green. The two rows that
moved last round were re-checked: both now assert the contract (a partial-view note and a recovery route, in either
mechanism's wording) and both pass. Nothing else on the hook path moved.

### Wrap path - still withdrawn, and here is what each row actually says

Re-running the fifteen with the coverage gate active leaves twenty failures. Their messages group into four kinds, and
only one of them looks like a real loss:

| Group | What the diff shows | Why it is not switched |
| --- | --- | --- |
| Vocabulary: `hookbrake: compacted` marker (3 rows) | the render's note reads `this view is a summary ...` instead | not a loss - the note and the route are both present, but the test pins one mechanism's spelling; re-expressing it is a decision to take deliberately, not inside a switch |
| Vocabulary: `FAILED <id>` line form (3 rows) | the render names the ids inside its share lines, not as `FAILED tests/...` | the identity survives; the canonical summary form does not. A reader can still find the id, so this is a wording change, but the wrap path is where tools that grep `FAILED` run |
| Golden files (2 rows) | wrap stdout differs from `golden_wrap_stdout_*.txt` by ~1,910 characters | the goldens are the wrap path's pinned contract; they get regenerated with a reviewed before/after, not as a side effect of a switch |
| **Recovery pointer missing (1 row)** | `recovery pointer missing from model-visible output` | **this one is a real regression**: on that payload the emitted view carries no pointer, so the original cannot be recovered from it. Not defensible, and it is the reason the wrap switch stays out until it is understood |

The remaining rows are the profit-gate and rerun-delta assertions, which follow from the same four groups.

So: the hook path is switched because every row on it is green and defended; the wrap path is not, because one row shows
a real loss of the recovery route and the rest need deliberate re-expression rather than a bulk update.
