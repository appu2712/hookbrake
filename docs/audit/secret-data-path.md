# Where a secret can go, and what stops it

HB-04 of the trust-readiness audit asks for a map of every surface a secret can travel through, a canary
test per surface, and a plain statement of the surfaces where protection does not apply. This is that map,
written from the code at the branch head and checked by `tests/test_secret_data_path.py`: one canary token
is planted in a tool output and in a command line, the surfaces are driven for real, and the token is then
looked for in what each surface emitted and in every file HookBrake wrote.

The rule the map is held to: **a canary that reaches a surface not listed here as unprotected is a
defect.** Adding a surface means adding a row and a test.

## Surfaces HookBrake writes or emits

| Surface | What travels | Protected by | Test |
| --- | --- | --- | --- |
| Hook `PostToolUse` payload to the host | the tool output the model will read | `redact_secrets` in `cli.py` before the payload is built; `hook_accounting` records the count | `test_secret_data_path.py::test_no_surface_emits_the_canary` |
| Hook stderr (operator's stream) | notices, warnings | notices only ever name the secret *type*, never the value | same |
| Wrapper stdout, hold mode | the command's output | redacted in `wrapper._run_without_store`/hold path before anything is emitted | same |
| Wrapper stdout, stream mode | the command's output, chunked | redaction runs on each chunk with a 256-character carry so a secret split across reads is caught whole | same |
| Wrapper stderr | the command's stderr | same redactor, separate counter | same |
| Redirect digest (stream mode) | the file the command redirected to | redacted before compaction and before the artifact is written (SEC-02) | `test_audit_29adb0e.py::Sec02...` |
| Compaction artifacts (`artifacts/*.log`) | the compacted payload, recoverable | written from already-redacted text; a redacted value is not recoverable, by design | `test_secret_data_path.py::test_a_retrieved_artifact_is_the_redacted_copy` |
| Artifact index (`artifacts/*.sqlite3`) | handle, path, hash, counts | no payload text is stored | `test_no_file_hookbrake_writes_holds_the_canary` |
| `session-deliveries.json` | the payload, the command line and the operation contract of each delivery | redacted at write time, file mode `0o600` (this commit) | `test_the_session_record_is_owner_only`, `test_no_file...` |
| Action log (`action_log.jsonl`) | one summary line per decision | `redact_secrets(..., strict=True)` in `actionlog.append` (SEC-06) | `test_the_action_log_is_redacted` |
| `state.db` metrics | strategy names, counts, sizes | no payload text; `reason` carries strategy/basis strings only | `test_no_file...` |
| `state.db` decision records | the decision's own JSON | counts and strategy fields; `notes` is the compact note, which names no secret | `test_no_file...` |
| Retrieval output (`hookbrake retrieve`) | the stored artifact | the artifact is redacted at write time, so retrieval returns the redacted copy | `test_a_retrieved_artifact_is_the_redacted_copy` |
| MCP tool results (`mcp_server._text_result`) | every tool result: artifact text, an answer built from repository files, a command's output | every string in the payload is redacted at the one surface all tool results pass through (this commit) | `test_an_mcp_tool_result_is_redacted` |

## Surfaces where protection does not apply

These are stated so that nobody reads the table above as a promise about them.

- **The host's own transcript and the model provider.** Whatever the hook hands the host is the host's to
  store, send and log. HookBrake redacts before the hand-off; it cannot see or clean what happens after.
- **The terminal.** Output that is not compacted is printed by the command itself, and a terminal's
  scrollback is not a surface HookBrake owns. The wrapper redacts the copy it emits, not the child's own
  writes to a tty it inherited before HookBrake saw it.
- **A file the command writes itself.** `pytest > out.log` creates `out.log` before any hook runs. The
  wrapper's redirect digest reads and redacts its *copy*; the file on disk is the command's.
- **Shell history and process listings.** A command line typed by the user is in their shell history and,
  while it runs, in the process table. HookBrake's firewall reasons about the command; it does not rewrite
  the user's history.
- **`--full` artifact export.** It prints the stored artifact, which is the redacted copy. A value that was
  redacted on the way in is not recoverable from it, by design; a value that was never matched by a pattern
  is not redacted anywhere, which is the residual risk of a pattern-based redactor.
- **Third-party tools HookBrake spawns.** `package_check` sends package names (not file contents) to a
  registry, and `mcpcost.py` spawns MCP servers; neither carries tool output.

## What this pass fixed

`session-deliveries.json` was written with the payload, the command line and the operation contract in
plaintext, and with the process umask's mode. A canary planted in a tool output and in a command line was
found in that file after a hook call and after each wrapper mode, and nowhere else. Fixed in this commit:
the stored payload and both command-shaped fields are redacted at write time (cached by content hash, so a
repeated payload is redacted once), and the file is created `0o600`.

Reproduction: `tests/test_secret_data_path.py` - before the fix,
`test_no_file_hookbrake_writes_holds_the_canary` and `test_the_session_record_is_owner_only` fail; after,
all six pass.

## Retention

The store is written from redacted text, but it is also never pruned: an artifact and its index row live
for the life of the install. `hookbrake artifact --prune` is the explicit route (dry run unless `--apply`), and
`docs/audit/artifact-retention.md` records the measurement, the bounds and what it does not cover.

## What is not covered yet

- The MCP artifact store's own files are covered by the same write path as the CLI's artifacts, but no
  canary test drives an MCP `retrieve` call end to end. The result surface is covered (the row above); the
  store is covered by the artifact tests, not by this file's canary.
- The canary is one provider token shape. A secret no pattern matches is not redacted on any surface; that
  is the design's boundary, not a bug in a surface.
