# Stored artifacts have no retention bound, and nothing prunes them

HB-10 of the trust-readiness audit, local artifact retention and privacy. The finding is not that a secret
reaches a stored artifact (that is HB-04's map, and the store is written from redacted text). It is that
nothing ever removes what is stored: every compaction that saves an artifact adds a file under
`artifacts/` and a row in `artifact-index.sqlite3`, and both grow for the life of the install.

## What was measured

A 205,418-byte test log, compacted 20 times with `--save-artifacts`, each run a different file so the
content hash differs and no run deduplicates:

```
files in <home>/artifacts:            20
bytes in <home>/artifacts:            4,112,968   (205 KB per run, uncompressed)
bytes in <home>/artifact-index.sqlite3:  28,672
```

Linear and unbounded: the store holds one full copy of every log HookBrake has ever compacted with
artifacts on. The index is beside the artifacts directory, not inside it (`artifacts.index_path`), and it
carries one row per stored artifact.

Two smaller leaks in the same place:

- An artifact a user deletes by hand leaves its index row behind. The row points at a path that no longer
  exists and stays forever; the index accumulates pointers to nothing.
- Nothing deletes an artifact automatically, and there was no command to delete one on purpose. The only
  route was finding the file in the home directory and removing it by hand, which also left the row.

## What this pass changed

`artifacts.prune(artifacts_dir, keep_days=..., keep_bytes=..., dry_run=True)` and its command
`hookbrake artifact --prune --keep-days N [--max-bytes M] [--apply]`.

- Two bounds, either or both. `--keep-days` removes artifacts older than that many days (default 30).
  `--max-bytes` then removes the oldest until the store is under the bound.
- **A dry run unless `--apply` is passed.** An artifact is the only way to recover what a digest replaced,
  so deleting one is a decision the user makes, not something a command does on its own. The dry run
  reports what it would delete and how many bytes that frees.
- Index rows go with their files, and rows whose file is already gone are removed too, so the index cannot
  grow a tail of dead pointers.
- It is not on a timer and it does not run at compaction time. HookBrake still never deletes a stored
  artifact behind the user's back; the difference is that there is now a route that does it on purpose.

On the same 20-run store, `hookbrake artifact --prune --keep-days 0 --max-bytes 1000000` reported
`would delete 16 artifact(s), 3,287,092 bytes; 4 kept`, and with `--apply`: `deleted 16 artifact(s),
3,287,092 bytes; 4 kept`. The directory went from 4,112,968 bytes to 825,876, and the index from 20 rows
to 4.

## Reproduction

`tests/test_artifact_retention.py`, five tests. Before this commit `hookbrake artifact --prune` was not a command at
all (`invalid choice: 'prune'`) and `artifacts.prune` did not exist, so all five fail; after, all five
pass. The tests pin the parts that matter rather than the arithmetic: the default deletes nothing, the age
bound deletes the file and its row and keeps the newest, the size bound walks oldest-first and stops as
soon as the store fits, an orphaned row is cleared, and the command needs `--apply`.

## What is not covered

- **The index file's own growth.** Rows are removed with their artifacts, but SQLite does not return the
  freed pages to the filesystem without `VACUUM`, so the index file stays at its high-water size. That is
  bounded by the number of artifacts ever stored, not by their bytes, and it holds no payload text.
- **Stray temp files.** Artifact writes go through a `.tmp-` file and a rename. A crash between the two
  leaves a `.tmp-` file that no index row names, so `prune` does not remove it. It is one partial copy, not
  a growing class, and it is named so a user can see it.
- **`session-deliveries.json` retention.** HB-04's fix made that file redacted and owner-only; it is still
  per-session and still not pruned by this command. Its cap is a separate row.
- **Anything the user turns off.** Pruning is opt-in. A user who never runs `hookbrake artifact --prune` keeps every
  artifact, which is the same behaviour as before this commit.
