# Triage of the twelve open items in `unresolved-risk-register.md`

`docs/audit/unresolved-risk-register.md` lists twelve findings as "REPRODUCED, not yet fixed". This is the
triage the release decision needs: for each one, whether a user can hit it as a defect, whether it is a
measurement artefact, or whether it is a limit the documentation should simply state - and what fixing it would
take. Nothing here is fixed; this is the choosing, not the doing.

Checked against the code at `dde615e` (0.6.0, after `fix/phase-b` merged), and re-checked for D1 and B3 when
those two were acted on. Where the finding's own wording was written against an older build, the row says what
the code does now, because seven of the twelve have moved.

## The twelve, classified

| # | Item | Class | At this head | What fixing it would take |
| --- | --- | --- | --- | --- |
| B3 | rerun-delta treats an identical `FAILED id - message` as identical output, so changed assertion values are collapsed | **Fixed at head - this row was wrong** | `failure_signatures()` hashes the summary message *and* the per-test detail block (the `E` assertion lines and frames), and says so in its docstring. Two runs whose messages match but whose values differ produce different signatures; pinned by `tests/test_b3_b4_b5.py::test_b3_changed_assertion_value_fingerprints_differently`. The first version of this row read the row text and the name `same_failures_note` without checking the signature function, which is exactly the kind of triage mistake this file exists to avoid. | Nothing. The row is corrected. |
| B4 | stderr merged into the text, error inferred from stderr presence, no exit status | **Fixed at head** | The wrapper keeps separate pipes for the two streams (`wrapper.py`, the stream path, with the comment naming directive 5.1.1), and the adapter keeps `tool_output` and `stderr` apart. | Nothing to fix; needs a regression test that pins the separation if one does not already exist (`test_stream_invariants.py` covers part of it). |
| B5 | session id falls back to the literal `default`, so state collides across workspaces | **Fixed at head** | `_default_wrap_session()` derives an opaque digest from the working tree, worktree, branch and CI run, so two checkouts never share loop history. | Nothing to fix; the register's row is stale. |
| C7 | injection scan capped at 200,000 characters, and a clean scan proves nothing | **Fixed (cap); residual is a documentation matter** | `injectscan.py` scans in overlapping 200,000-character windows, so the whole text is covered, not truncated. A clean scan still proves nothing, which the README says. | Nothing to fix on the cap. The "proves nothing" half belongs with HB-14: a labelled corpus and a precision/recall table. |
| C8 | secret scan has the same cap, and is warn-only after exposure | **Fixed (cap); warn-only is by design** | `secretscan.py` windows with a 1,024-character overlap and says in its own comment that the warning is advisory because the redactor is the enforcement path. | Nothing to fix. If the warning's wording ever implies enforcement, that is a docs change, not a code one. |
| C9 | bare `429` and `rate limit` in source text raise the warning | **Fixed at head** | `ratelimit.py` requires HTTP/status context (`HTTP 429`, `status_code = 429`) rather than a bare number, and the comment names finding C9. | Nothing to fix; needs a regression test if the fix has none. |
| C10 | latency-log trim is a read-modify-write without a lock, so concurrent lines are lost | **Fixed at head** | `latency.record()` takes an exclusive lock around both the append and the trim, writes the trimmed file through a unique temp file and replaces atomically, and a trim failure still leaves the append (`latency.py`, comment naming C10). | Nothing to fix. Worth a concurrency regression test: N parallel writers, then assert the line count. |
| C11 | the style note can arrive twice (hook path plus `style-note`) | **Not re-verified this round** | Both entry points still exist (`cli.py` feature path and the `style-note` subcommand); whether they can both fire in one session depends on the session store, which I did not exercise here. | A test that runs both paths in one session and counts the notes. Until then this row is honest as "unverified", not as "still broken". |
| C16 | extended firewall lexical rules flag quoted text | **Real defect, precision** | Still plausible: the extended tier is lexical, and quoted text is still text. The audit's own corpus (HB-03) counts 0 false positives on its benign set, so this is narrower than "quoted text breaks it". | A labelled set of commands that quote dangerous-looking text (`echo "rm -rf /"`, `grep -r 'DROP TABLE' docs/`) and a decision per case: allow, warn or deny. Fixing it means the parser knows which tokens are data, which is a rule-engine change. |
| C18 | a legitimate test addition raises the tampering notice | **Documented limit, wording fixed** | The notice still fires once per test path per session; its wording now says the patch adds a test and is information rather than suspicion (`tests/test_c18_editguard_wording.py`). It never blocks unless `--strict-tests` is on. | A labelled set of test edits with a measured precision figure, then either accept the notice as a once-per-path information line (what it is now) or narrow the trigger. |
| C19 | every MCP result carries the payload twice (content and structuredContent) | **Documented limit, deliberate** | Both revisions of the MCP surface define `structuredContent`, so the serialized copy in `content[0].text` is there for clients that read only text (`mcp_server.py`, comment at the `_text_result` definition). | Nothing to fix without knowing which clients read which field; the cost is tokens, and the alternative is an empty `content` for text-only clients. |
| D1 | retrieve is an unbounded recovery path beside the bounded `artifact` command | **Fixed and verified** | The window is bounded (20,000 default, 200,000 maximum per request) and reports the total plus the exact continuation. `--full` is now bounded too: `retrieval.MAX_FULL_CHARS` (1,000,000) refuses a larger read with a message naming `--offset`/`--limit`, and `--out` streams the stored bytes in 1 MiB chunks, so an export has no size ceiling and no whole-file string. | Nothing left. `tests/test_retrieve_full_bound.py` pins the refusal, the window as the way through, the streamed export and the byte-exactness of it. |

## The four worth acting on first

1. **D1 (unbounded retrieve).** Fixed: `--full` is bounded and `--out` streams (see the row above).
2. **C10 (latency log).** Already fixed in code; what is missing is the concurrency regression test that would
   have caught it. Cheap to add and it protects a fix nobody can see.
3. **C16 (quoted text in the extended tier).** Real precision cost, but fixing it is a rule-engine change and
   needs a labelled set first; the corpus already gives a starting point.
4. **C11 (style note twice).** Needs a reproduction before it is worth a decision.

B3 was on this list and came off it: the signature already includes the detail block, so the row was wrong rather
than the code. That is the second of the twelve to be corrected by reading the code instead of the row.

## What I would not ship as a fix

- **C7, C8, C9, B4, B5, C10** are already fixed at this head; their rows are stale. The action is to correct the
  register, not the code.
- **C18, C19** are documented limits whose wording is the honest part. Changing behaviour here would trade a
  known cost for an unknown one.
- **C11** needs a reproduction before it is worth a decision.
