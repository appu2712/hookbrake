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

## 06.6: the selection queries

`src/hookbrake/selection.py`. Five questions, each returning an `Answer` with the evidence behind it, a certainty
(`exact` / `partial` / `unknown`), a note saying what it does not know, and `permitted` - which stays
`native-retrieval`, because the directive's rule is that a graph relationship is not task relevance and an unobserved
link must not close the door on looking.

| Question | How it is answered | Certainty it reports |
| --- | --- | --- |
| which file corresponds to an observed error | `event -> file` from the stored artifact | `exact` when a location was stored, `partial` when the event had none, `unknown` when nothing stored mentions the identity |
| which earlier evidence is stale because a file changed | path match from the file nodes to their artifacts | `partial`, always, with the note saying it is a path match and not a content comparison - the artifact index stores whole payloads, not per-file hashes |
| which stored outputs are relevant to a failing thing | the graph's `siblings`, ranked by shared failing identities | `exact` for the ranking, with the note that it is not task relevance |
| what has already been delivered and is still available | the 06.2 exposure records, `available` only, with the recovery route | `exact` when every record is available, `partial` when some are unknown or pruned, `unknown` with no records |
| what is missing, unknown or mandatory | graph truncation, an empty store, mandatory items with no evidence, unknown-availability deliveries | `unknown` whenever a gap exists; never claims a requirement is met |

Two of them exist because of bugs found while writing them: the artifact side of `contains` is the undirected
neighbour (the edge runs artifact -> event, so a directed lookup returned nothing), and `stale_evidence` must say it is a
path match rather than let a caller read it as proof that the evidence is affected.

Ten tests in `tests/test_selection_queries.py`. Nothing here changes what the model sees: these are local controller
queries, and the directive's own condition for building a compact view - explicitly requested, or live-proven net
benefit - is not met by anything measured so far.

## The two version fields, now filled

The previous round recorded `source_version` and `policy_version` as empty and called that honest. It was honest and it
was a hole, so it is closed rather than left standing. Both are cheap:

- `session_identity.source_version(cwd)` returns the project revision from the same file-based git read the scope
  already does: `.git` or the worktree's `gitdir:` file, then `HEAD` and its ref. No subprocess, no repository content.
- `session_identity.policy_fingerprint(config)` digests the thirteen settings that decide how a payload is treated
  (thresholds, redaction and strictness, pointer mode, dedup on/off, the four host-contract flags, the character-floor
  and prefetch switches) into `p-` plus 12 hex. Recording the settings themselves would put configuration in an audit
  row; a digest answers "same policy or not" and nothing more.

Both call sites now pass them. Verified end to end on a wrap run inside a git repository:

    exposure_id = hb-x-a9c350b283550c93   producer = wrapper     representation = compacted
    source_version = d282945d59ad2af1ff87220728c9c1ac12e0c9dc    policy_version = p-c4e80a72ea08
    recovery = hb-80f3e2097b25            event_ids = ['1']
    operation_contract = bash -c cat '<fixture>'

The `recovery` field was empty on the first attempt for a real reason worth recording: the value was read from the
module's globals instead of the local compaction object, so the field silently recorded "no route back" when there was
one. The end-to-end run is what caught it; a unit test on `apply()` could not have.

## Suite

    collected 1793  =  620 + 687 + 486        (chunks, reconciled against the whole-suite collection)
    results   1791 passed, 2 skipped, 5357 subtests
