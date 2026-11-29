# ASSESSMENT: opt-in privacy-preserving recovery handle (no implementation yet)

## Existing retrieval capability (checked)
CLI subcommands today: hook, audit, compact, redact, install, doctor, mcp, stats,
wrap. NONE retrieves a saved artifact by id. The ONLY recovery route is the
absolute path printed in the model-visible compaction marker; the agent reads it
with a shell command. Artifacts are stored post-redaction as
HOOKBRAKE_HOME/artifacts/<sha256-prefix>.log, mode 0600 (verified by
tests/test_wrap_recovery.py through the real CLI).

## The tradeoff (reviewer framing, agreed)
The pointer path is the recoverability invariant: it is the model's only route
back to collapsed passing items and trimmed context. Stripping it breaks
recovery. Keeping it leaks local filesystem layout (home dirs, /tmp layout,
usernames) into provider-bound text.

## Proposal: opt-in handle mode, default unchanged
New config key, e.g. `recovery_pointer = "path"` (DEFAULT, today's behavior) or
`"handle"`. In handle mode the marker prints a handle instead of a path, e.g.
  [hookbrake: compacted 31,413 -> 3,828 chars (-87.8%) | raw log: hookbrake artifact 1d307f852619]
retrieved via a NEW minimal subcommand `hookbrake artifact <id>` that resolves
the id inside the current HOOKBRAKE_HOME/artifacts and prints the file to
stdout. Retrieval stays an ordinary shell command, so every supported agent
harness can use it unchanged.

Properties:
- Zero default change: existing users and hooks see identical output.
- Artifact naming already uses sha256 prefixes; the id IS the filename stem,
  so no index is needed. Resolution is confined to the current HOOKBRAKE_HOME.
- Fail-closed lookup: an unknown or malformed id prints a generic "not found"
  (no path oracle, no directory listing).
- Storage semantics unchanged: artifacts remain post-redaction (redacted values
  are not recoverable in either mode, by design) and mode 0600.
- Estimated size: small (~60-100 lines + tests): one config field, one marker
  branch in compactor._footer, one subcommand.

## Open questions for review
1. Should handle mode become the default in remote/CI contexts later? (Keep
   opt-in for now.)
2. Multi-home setups: retrieval resolves only against the CURRENT
   HOOKBRAKE_HOME; a handle from another home reports "not found" (acceptable,
   document it).
3. Marker wording: the handle string itself must not look like a path.

Recommendation: implement behind the config opt-in in a follow-up patch with
tests (round-trip retrieval, not-found behavior, default output byte-identical
to today). Not implemented here.
