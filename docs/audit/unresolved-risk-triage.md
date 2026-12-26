# Triage of the twelve open items in `unresolved-risk-register.md`

`docs/audit/unresolved-risk-register.md` lists twelve findings as "REPRODUCED, not yet fixed". This is the
triage the release decision needs: for each one, whether a user can hit it as a defect, whether it is a
measurement artefact, or whether it is a limit the documentation should simply state - and what fixing it would
take. Nothing here is fixed; this is the choosing, not the doing.

Checked against the code at `dde615e` (0.6.0, after `fix/phase-b` merged). Where the finding's own wording was
written against an older build, the row says what the code does now, because six of the twelve have moved.

## The twelve, classified

| # | Item | Class | At this head | What fixing it would take |
| --- | --- | --- | --- | --- |
| B3 | rerun-delta treats an identical `FAILED id - message` as identical output, so changed assertion values are collapsed | **Real defect, narrow** | Still true: `rerun_delta.same_failures_note` keys on the id and message text. Two runs that fail the same test with the same message but different expected/actual values read as "same failures". | Include the assertion values in the signature (or the diff hunk of the failure block), and a test with two runs of the same test whose values differ. Small, local. |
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
| D1 | retrieve is an unbounded recovery path beside the bounded `artifact` command | **Real defect, narrow** | `read_window()` is bounded (20,000 default, 200,000 maximum per request) and reports the total plus the exact continuation. But `hookbrake retrieve --full` reads the whole stored file into memory (`retrieval.read()`), and `--out` writes it whole. A very large artifact therefore costs an unbounded read on a path a model can call. | Bound `--full` by size (refuse above a limit and point at `--offset`/`--limit`, or stream it), or make `--full` an operator-only flag that the model-facing surface does not expose. Small and testable. |

## The four worth acting on first

1. **D1 (unbounded retrieve).** Real, small, and on a path the model can reach: a size check plus a test that a
   refusal names the bounded route. Lowest cost, clearest win.
2. **B3 (rerun-delta collapses changed values).** Real and quiet: it can hide a changed expectation behind
   "same failures", which is exactly the class of mistake the compaction work exists to prevent. Local fix.
3. **C10 (latency log).** Already fixed in code; what is missing is the concurrency regression test that would
   have caught it. Cheap to add and it protects a fix nobody can see.
4. **C16 (quoted text in the extended tier).** Real precision cost, but fixing it is a rule-engine change and
   needs a labelled set first; the corpus already gives a starting point.

## What I would not ship as a fix

- **C7, C8, C9, B4, B5, C10** are already fixed at this head; their rows are stale. The action is to correct the
  register, not the code.
- **C18, C19** are documented limits whose wording is the honest part. Changing behaviour here would trade a
  known cost for an unknown one.
- **C11** needs a reproduction before it is worth a decision.
