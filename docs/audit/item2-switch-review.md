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
