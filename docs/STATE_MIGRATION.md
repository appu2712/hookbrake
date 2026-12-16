# State upgrade and rollback

Stop HookBrake writers and retain your previous compatible build before a planned upgrade. The configured store is `HOOKBRAKE_DB` if set, otherwise `state.db` in `HOOKBRAKE_HOME` (by default `~/.hookbrake`). The wrapper can use a different fallback when the configured store is unavailable; check the wrapper's fallback warning before selecting a store. Never use a worktree or broad temporary-directory search to infer which store is active.

Opening `StateStore` checks SQLite metadata first. An unmarked database is version 0; the current metadata version is 2. A nonempty legacy database gets a private, uniquely named `state.db.v0.<timestamp>.<suffix>.bak` beside the database before migration. The SQLite backup API captures committed WAL rows; do not copy the live database file. Metadata steps run in a transaction, then the normal initializer checks its application tables. A migration error rolls back the transaction and retains any snapshot. An unreadable version or a newer version is refused by the store; surrounding host integrations may report the store unavailable and continue without stored state. Investigate the warning rather than assuming a write succeeded.

The application does not prune state backups. Keep them private: the state can contain command metadata and paths. The SQLite backup is not a backup of configuration, artifact files or logs. Keep those separately if required and do not send them as support attachments without reviewing their contents.

## Rehearse before restoring

1. Stop all writers. Preserve the active database and any sidecars separately. If there are unresolved sidecars or you cannot stop writers, do not restore over the active file.
2. Identify the backup, verify the state version and choose a binary compatible with that version. The rollback helper takes explicit paths; there is no `hookbrake migrate` CLI command.
3. From an environment where HookBrake is importable, set `HB_BACKUP` to the chosen backup and `HB_SCRATCH` to a **new path in a private scratch directory**. Rehearse on that path only:

   ```sh
   python - <<'PY'
   import os, sqlite3
   from contextlib import closing
   from pathlib import Path
   from hookbrake.migration import restore, schema_version

   backup = Path(os.environ['HB_BACKUP'])
   scratch = Path(os.environ['HB_SCRATCH'])
   if scratch.exists() or scratch.is_symlink():
       raise SystemExit('Choose a new scratch path')
   restore(backup, scratch)
   with closing(sqlite3.connect(scratch.resolve().as_uri() + '?mode=ro', uri=True)) as db:
       assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
       print('schema version:', schema_version(scratch))
       print('tool call rows:', db.execute('SELECT COUNT(*) FROM tool_calls').fetchone()[0])
       print('metrics rows:', db.execute('SELECT COUNT(*) FROM metrics').fetchone()[0])
   PY
   ```

4. Verify the expected row counts and run a small smoke check on scratch with the compatible binary, setting `HOOKBRAKE_DB` to the scratch path. The current binary may upgrade the scratch on open; use the previous binary to rehearse a downgrade. Reconcile the recovery point: writes after the backup are not present in it. After approval for the actual cutover, restore to a fresh private path and point `HOOKBRAKE_DB` there; retain the former active files until verification is complete.
5. If a backup is missing, corrupt, points to the wrong version, or restore fails, leave the active files alone. Keep diagnostics and locate a verified earlier backup or use the matching newer build. Do not retry against the only copy.

## Configuration

Configuration is TOML, not part of the SQLite schema. Review a private copy before updating, and use `hookbrake config list` and `hookbrake config get KEY` to check effective settings. `strict_redaction` defaults on and can mask non-secret assignments; turning it off does not disable broader `strict_policy`, which remains a separate setting. To roll back configuration, first validate the preserved TOML with the compatible binary against a scratch home. There is no automatic versioned TOML migration in this change.
