# P06.2: content exposure records

The directive's point is that a command running is not evidence that the model saw anything, and that a matching hash
of a source file proves nothing on its own. So the record says what reached the model, and it says what it does not
know.

## What a record holds

`session_dedup.Delivery` is now an exposure record. Every field 06.2 names:

| Field | What it is |
| --- | --- |
| `exposure_id` | `hb-x-` plus 16 hex, derived from session, hash and sequence: stable and safe to log |
| `event_ids` | the tool-call ids that produced this delivery |
| `content_hash` | the safe hash of the bytes as delivered, line endings normalised |
| `producer` | `wrapper`, `hook`, `mcp`: which path delivered it |
| `operation_contract` | the operation as recorded, e.g. `Bash: pytest -q` |
| `representation` | what actually reached the model: `full`, `compacted`, or `reference` |
| `session_id`, `request_id`, `turn` | the scope id from P06.1, plus request and turn when the caller has them |
| `availability` + `availability_basis` | `available` / `unknown` / `unavailable`, and how that was arrived at (`host_reported`, `assumed-from-delivery`, `local-evidence`) |
| `source_version`, `policy_version` | what the content came from and under which policy it was delivered |
| `recovery` | the artifact handle when a route back exists, empty when none does |
| `unknown_or_pruned` | true until the host says otherwise |

`describe()` renders the auditable form: no path, no account id, and the session is the P06.1 scope id rather than a raw
host id.

## The two refusals that matter

**Unknown is not a yes.** Availability defaults to `unknown` with basis `assumed-from-delivery`, and
`usable_for_reference` is true only for `available`. A reference to content the model may no longer hold costs a turn to
discover, so an unproven availability emits the original and the reason names the status and its basis. The only
evidence of availability this product has is the host contract's retention statement: when the host has said it keeps
earlier content, the exposure is recorded `available` with basis `host_reported`; otherwise it is `unknown`. That is
06.4's "unknown native context lifecycle: disable automatic session dedup by default", implemented as the default rather
than as a switch someone has to remember to leave off.

**A hash is not an exposure.** An exposure record exists only when this path delivered bytes. `test_a_matching_hash_is_not_an_exposure`
computes the hash of a payload the session never received and asserts there is no record for it and no reference: reading
a file is not the model having seen it.

## Eviction keeps the facts

`mark_unavailable(session, exposure_id)` flips availability to `unavailable` with basis `local-evidence` and **never
deletes the record**. Hash, size, event ids, producer, operation and recovery route all survive; only usability changes.
That is the directive's "the obligation to retain facts survives session-state eviction", and it is what lets a later
audit answer "was this delivered, and is it gone" instead of finding nothing.

## Where the fields are filled

| Path | producer | event_ids | representation | recovery |
| --- | --- | --- | --- | --- |
| `wrapper.py` (hold and stream) | `wrapper` | the tool call id | `compacted` when a strategy applied, else `full` | the compaction's artifact handle when one exists |
| `cli.py` (hook path) | `hook` | the event's call id | `compacted` when a compaction note was emitted | the handle when the compaction stored an artifact |

`source_version` and `policy_version` are plumbed through `apply()` and left empty at both call sites: the wrapper does
not currently carry the project revision into the dedup call. Recording nothing is the honest state; inventing a
version would not be.

## Tests

`tests/test_exposure_records.py`, eight rows: every field present and correct; unknown by default and not a yes; the
host retention statement as the only thing that makes a reference possible; eviction keeping facts and losing usability;
a matching hash not being an exposure; the v1-file round trip loading as `unknown`; the described record carrying no
path; and a reference delivery recorded as `representation=reference` rather than as the payload.

`tests/test_session_dedup.py` gained a `_exposed()` helper: its rows now record the availability a safe contract asserts,
because a delivery recorded with no availability evidence is `unknown` and `unknown` is not a yes.

## Suite, and a chunking bug this round caught

The suite is now split across commands because a single invocation exceeds the 120-second command cap. Splitting has its
own failure mode and it bit this round: the chunk ranges were `1,55 / 56,110 / 111,166`, and after two new test files
were added the ranges no longer covered the last file, so `test_wrap_retrieve_banner.py` silently stopped being run. The
per-chunk totals looked healthy.

The fix is the reconciliation, not the arithmetic: `pytest --collect-only` for the whole suite must equal the sum of the
chunks' collected counts before any total is reported.

    collected 1782  =  611 + 677 + 494        (chunks)
    results   1780 passed, 2 skipped, 5357 subtests
