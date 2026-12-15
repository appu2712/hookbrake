# Cohort 3 result: the machine-readable payload guard

Preregistered in `docs/audit/p11-holdout3-preregistration.md` at commit `56cc9da`, before any file in the cohort was run.
Two conditions, both reported. Local characters; no provider token count exists here.

## Primary condition: shapes on (the fixed configuration)

| File | native | controller | choice |
| --- | --- | --- | --- |
| json_openapi_spec.json | 20,666 | 12,944 | compactor, lexical |
| json_ci_jobs.json | 305,379 | 241,797 | compactor, lexical |
| json_lockfile.json | 57,635 | 45,410 | compactor, lexical |
| ndjson_events.ndjson | 76,630 | 76,630 | decline (pass-through) |

Totals: controller 376,781 against native 460,310 and against the best single simple strategy's 376,781. Noninferior on
the total and on every file, 1 decline, 0 unsafe selections, 0 overhead characters, emitted byte-identical to native
everywhere in shadow mode.

**The acceptance criterion for the defect fix holds with zero exceptions**: all three JSON payloads parse, every value
equals the original, and no footer line appears in any emitted JSON. The NDJSON file is emitted byte-identically with
every line still parsing, which is the preregistered behaviour for a format where dropping or merging records would
change the data.

## Control condition: shapes off (the default)

All four files decline and pass through byte-identically; totals 460,310 = native. That is the disabled-state contract:
a feature that is off does not fall back to a lossy path.

## Two runs of the primary condition, and why

The first primary run reported the compactor's JSON candidates as failing their verifier. That was a bug in the
evaluation's comparator, not in the product: `_simple` knew the artifact-recoverable and diagnostic-facts routes but not
the new lexical route, so it judged a payload that lost nothing by the fact-level check. The controller, which does know
the route, selected them correctly, so the two halves of the same report disagreed.

The comparator was fixed to verify a lexical candidate with the lexical invariant, exactly as the controller does, and
the primary condition was run again. The short version, worth keeping: two halves of one report disagreed because one
of them knew a route the other did not, and the controller was the one that was right. Both runs are reported here rather than only the second. The controller's numbers
are identical in both (376,781; the same four choices); what changed is only the comparator's classification of the
compactor's output. The preservation criterion held in both runs.

## What this closes and what it does not

Closed: supervisor item 1's defect. A machine-readable payload can no longer be invalidated by automatic compression.
The guard sits in the compactor, so it covers every path that calls it - the wrapper, the hook, the controller and the
CLI - and not just the one that produced the failure. Behavioural tests cover the five columns (positive trigger,
negative control, disabled state, config precedence, failure path), 15 assertions in `tests/test_machine_readable.py`.

Not closed: the P11 gate overall. It still cannot be claimed: the endpoint is local characters, the controller selects
with hindsight, and no live host has measured anything. Cohort 1's holdout remains failed and cohort 2 remains spent;
neither was re-run.

Not addressed here: aligned-table payloads. A fixed-width table is machine-parseable in a weaker sense, and the table
shape remains lossy by declaration. Whether tables belong under the same guard is a question for the next milestone,
not something this fix silently decided.
