# P11 cohort-2 result: run once, under the settled standard

Standard: `declared-class-with-count`, settled by the user on 15 Dec 2026 and recorded in the amendment to
`docs/audit/p11-holdout2-preregistration.md` at commit `9afb620`, before this run. Cohort: the four preregistered files
in `tests/fixtures/holdout2/`. This is the one run. It is not repeated.

```
split: cohort2   standard: declared-class-with-count
fixture                              native   compactor  diag-events   controller
holdout2/json_github_issues.json     102716        4305        n/a      4305 compactor
holdout2/json_npm_audit.json          18695        3939        n/a      3939 compactor
holdout2/table_ps_aux.txt             38972        3938        n/a      3938 compactor
holdout2/table_kubectl_pods.txt       38492        3803        n/a      3803 compactor

totals: native 198,875 | compactor 15,985 | diagnostics-events 198,875 (not applicable, falls back) | controller 15,985
best single simple strategy: compactor at 15,985 -> controller noninferior on the total and on every file
declines: 0 of 4   overhead chars: 0   emitted == native everywhere: true   unsafe selections: 0
```

Local characters of the payload the model would see. Not provider tokens.

## What the run says

1. **The candidate set does reach these families**, through the compactor's shape paths (JSON compaction and aligned-table
   compaction), so the expected "everything declines" outcome did not happen. Diagnostics does not apply and correctly
   falls back.
2. **Every preregistered clause holds for this cohort**: noninferior on the total and per file, zero unsafe selections,
   zero model-visible overhead, shadow emission byte-identical, no added call.
3. **No declines**, which is the second corpus in a row where the decline path was never taken. It is still exercised
   only by tests. Two corpora of large tool payloads are not evidence that declines are rare in general.

## What the run exposes, and this document does not hide

**The compacted JSON is no longer JSON.** For both JSON files the model-visible payload fails `json.loads` after
compaction: the render elides and appends hookbrake footer lines. The settled standard admits it because the recovery
route verifies - the stored original is intact and named - and that is exactly what the standard promises. But a model
that needed to parse the payload now cannot, and no clause of the gate measures that. The mechanism that keeps valid
JSON with identical values exists in the product (`shapes.compact_json`, lexical preservation) and is not in the
controller's candidate set.

That is a finding for a later phase, not a change made now: P11 stops here, and adding a standard or a strategy after
seeing this cohort would be tuning on the cohort. The honest summary is that the settled standard is a recovery
standard, not a validity standard, and the JSON family is where the difference shows.

## Gate status: still UNCLAIMED overall

| Clause | State |
| --- | --- |
| Noninferior on the preregistered dev evaluation | met (7,042 vs 20,468 at the old default; the settled standard does not change the dev choices) |
| Holds out independently | **cohort 1 failed** under the old default; **cohort 2 passed** under the settled standard. Mixed, and the standard changed in between by documented amendment, so the clause is not claimed as met |
| Never chooses an unsafe candidate | met under the settled standard's definition of safe; the JSON parseability point above is outside that definition |
| Zero hidden model-visible overhead | met |
| Fallback tested | met |
| No automatic promotion | honoured: off by default, shadow only, no emission path wired |

One more limitation of the numbers: the evaluation's comparator does not add the stated-omission line, so at the settled
standard the controller pays a few dozen characters the comparator does not. On these four files no statement was
needed (nothing diagnostic was dropped), so the comparison is clean here; on a payload that does need one, the
comparator would have to state its omission too before the two numbers mean anything. Cohort 1 was not re-run to
settle that, by design.
