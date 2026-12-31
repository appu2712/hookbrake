# Opt-in artifact-handle recovery mode (implemented)
# Companion to docs/PRIVACY-HANDLE-ASSESSMENT.md. Default behavior is byte-identical
# to before (golden-pinned).

## Goal
Let a user opt OUT of printing absolute local paths into model-bound text,
without breaking the recoverability invariant. Default output is unchanged and
pinned whole-string by tests/test_marker_goldens.py (path-mode goldens).

## Config
`recovery_pointer = "path"` (default) | `"handle"`, in the user/global config
(~/.hookbrake/config.toml or HOOKBRAKE_HOME/config.toml). Repo-local
hookbrake.toml may only TIGHTEN (path -> handle), never loosen, matching the
existing untrusted-repo rule pattern; invalid values fail closed (ConfigError).
Implemented as the enum field `_ENUM_FIELDS` in config.py with the same
warn-and-ignore path as the other repo restrictions.

## Marker in handle mode
  [hookbrake: compacted 5,869 -> 1,171 chars (-80.0%) | recover: hookbrake artifact 80f3e2097b25]
The `recover:` prefix is deliberately distinct from the path-mode `raw log:`
prefix, so a model or script can tell which recovery route applies. The id is
the artifact filename stem (sha256 prefix, 12 lowercase hex): no index, no path
characters. The omitted-failures hint has a handle-mode variant that pipes
`hookbrake artifact <id> --full` into grep instead of printing a path. The
total-output sizing simulation uses an equal-shape fake for the mode in use.

## `hookbrake artifact <id> [--full] [--lines A:B]`
- BOUNDED BY DEFAULT, IN BYTES: files up to 4,000 bytes print whole; larger
  artifacts print the first + last 2,000 bytes (seek-based, never a whole-file
  load) with an explicit "[hookbrake: N bytes omitted; rerun with --full or
  --lines A:B]" notice, so a retrieval does not re-inject the volume
  compaction removed. Verified against a sparse 50 MB artifact.
- `--full` streams the artifact to stdout in chunks, BYTE-EXACT: no decoding,
  no locale dependence; invalid UTF-8 and CRLF survive unchanged.
- `--lines A:B` streams sequentially, splits on LF ONLY (matching what
  `grep -n` / `sed` call line numbers; str.splitlines' extra boundaries are
  not used), stops reading after line B, and is capped at 400 lines AND
  20,000 bytes with a "[hookbrake: --lines output capped ...]" notice, so
  `--lines 1:99999999` cannot re-inject the log either. Bad ranges are a plain
  usage error (exit 2, validated before any filesystem access).
- STRICT ID VALIDATION: only ^[0-9a-f]{12}$. Every failure mode - malformed id,
  unknown id, symlink at the target, non-regular file, foreign ownership -
  produces the SAME generic actionable stderr line and exit 2:
    hookbrake: artifact not found or unreadable (id is the 12 lowercase hex
    characters from a 'recover:' marker; the current HOOKBRAKE_HOME must be
    the one that wrote the artifact)
  No oracle for which ids exist, no path echo, and the message tells the user
  the two things to check.
- Resolution: exactly <current HOOKBRAKE_HOME>/artifacts/<id>.log, opened
  O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_NOCTTY on POSIX: O_NONBLOCK means a FIFO
  planted at the path fails the regular-file check instead of hanging the
  open; O_NOCTTY refuses a controlling terminal from a device node. Then
  fstat-checked: regular file AND st_uid == euid (current-owner only; tested
  via a mocked euid, no root needed). Read-only: never writes, never follows
  links, never prints the resolved path. Read errors after a successful open
  (EIO, races) fail closed into the same generic error.

## Disclosure reduction, not access control
This mode reduces what lands in model-bound text (no local usernames, directory
layout, or mount points in the pointer). It is NOT an access-control boundary:
anyone with local shell access as the same user can already read the artifacts
directory (files are 0600, owner-only). The owner check and O_NOFOLLOW are
hygiene against accidental or planted oddities at the expected path (symlinks,
FIFOs, device nodes, another user's files), not a privilege boundary, and the
generic error avoids turning the subcommand into an existence oracle. Saying
"handle mode" in docs must not imply stronger isolation than this.

## Artifact writer contract (compactor._write_artifact)
The id is sha256[:12] of the POST-REDACTION bytes (both the CLI `compact
--save-artifacts` path and `wrap` redact before compacting). Writes are
crash- and collision-safe: content goes to a fresh O_EXCL temp name in the
same directory with mode 0600 AT CREATION (not chmod after), is closed, and
is then hard-linked to the final name. A hard link fails rather than
overwrites: a reader never sees a partial file; an existing identical file
(verified through a no-follow fd: regular, owned by this user, same bytes) is
reused, and a legacy loose mode on it is tightened to 0600 via fchmod on that
fd; an existing DIFFERENT file (48-bit prefix collision or plant), a symlink,
or another user's file is never clobbered or written through - nothing is
written and the marker honestly says "full output could not be saved".
Tested in tests/test_artifact_writer.py.
SHIPPED-CONTRACT CHANGE: the previous writer REPLACED a
planted symlink or a stale same-name file; tests/test_artifact_safety.py
pinned that. It now fails safe instead, and those two tests were updated with
the change marked in their docstrings. The 0644->0600 tightening property
(test_wrap_installer_perms2.py) is preserved unchanged.

Known writer limitations (documented, fail-safe, no change needed):
- os.link needs hard-link support. On filesystems without it (some network or
  FAT mounts) the write returns None and the marker says "full output could
  not be saved": recovery is lost for that run, nothing unsafe happens. There
  is deliberately no O_EXCL-create fallback, because a direct final-name
  create can leave a partial file visible after a crash. Tested via a mocked
  os.link failure in tests/test_artifact_writer.py.
- A crash between the temp write and the link leaves an orphan `.tmp-*` file
  (0600) in the artifacts dir. Orphans are never advertised or read by
  `hookbrake artifact` (ids resolve only to <id>.log). There is no cleanup
  yet; they accumulate until manually removed.
- A stale PARTIAL file at a final name (e.g. left by an older non-atomic
  writer) blocks that content id forever: it never matches the real content,
  so saving fails safe every time. Rare; recovery lost for that id only.

## Known caveats
- Repo-config REJECTION warnings print the repo config path on stderr
  ("ignoring recovery_pointer=... from repo config '<path>'"). In handle mode
  with a repo config present, that stderr can reach the model. It is
  config diagnostics, not artifact-related, and the same wording pre-dates
  this feature for the other restricted fields. Pinned by
  TestRepoTrustForPointerMode.test_repo_may_not_loosen_back_to_path.
- The handle-mode hint's suggested command (`hookbrake artifact <id> --full |
  grep ...`) works when hookbrake is on the shell's PATH and HOOKBRAKE_HOME
  is in the child environment - the same precondition the wrapped runs
  already operate under.

## Tests (tests/test_artifact_retrieval.py, tests/test_marker_goldens.py)
- --full round-trip byte-exact through the real wrap CLI (handle mode).
- bounded default + notice; --lines middle range; bad ranges rejected.
- non-default-home round-trip; cross-home miss -> generic error.
- malformed-id matrix -> identical generic error + exit 2, empty stdout.
- POSIX: symlink target refused, non-regular target refused, artifact is 0600.
- handle-mode goldens + no-path-leak assertions on wrap stdout.
- repo trust: tighten allowed, loosen refused with warning, invalid fails closed.
- foreign ownership: refused via fstat st_uid == euid, tested in-process with
  a mocked geteuid (no root needed).
- symlink, FIFO and directory targets refused identically (POSIX tests).

## Location fallback (2026-12-31)
When the configured artifacts directory cannot take a new file - a sandbox whose write allowlist is the working
tree, a read-only home - the writer saves to a per-user location outside any working tree:
`$XDG_RUNTIME_DIR/hookbrake-<uid>/artifacts`, else `<temp>/hookbrake-<uid>/artifacts` (0700, artifact index beside
it). The reader searches the same directories in the same order (`retrieval.search_dirs`), so a printed handle still
opens. The fallback is used only when a probe shows the configured directory cannot accept a new file: a symlinked
artifacts directory, a planted file at the content-derived name, and a file owned by another user are refusals and
are never routed around. When no location can be written, the footer says "full output could not be saved" and names
the directory it would have gone to, so the user can re-run the command outside the sandbox. A host where no such
location exists is a host capability gap, recorded as one.

## Out of scope
Changing the default mode; recovering redacted values (impossible by design:
artifacts are post-redaction); remote/shared artifact stores; TTL/eviction.

## RELEASE NOTE (no-clobber contract change)
The artifact writer no longer replaces a planted
symlink or a stale different-content file at <id>.log. It leaves the existing
file untouched and the run reports "full output could not be saved".
Rationale: never overwrite foreign content; a 48-bit hash-prefix collision or
plant must not destroy data, and a reader must never see a partial file.
Cost: anyone who can write the artifacts dir can make a specific
output unsaveable (denial of recovery, not disclosure - they already have
write access there), and a stale partial blocks its id. Changed shipped
tests: tests/test_artifact_safety.py
(test_planted_symlink_to_existing_file_is_not_followed,
test_stale_same_name_file_is_not_clobbered) - docstrings mark the change.
Preserved unchanged: 0644->0600 tightening for identical-content existing
artifacts (tests/test_wrap_installer_perms2.py).
