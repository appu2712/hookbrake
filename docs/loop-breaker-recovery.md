# When the loop breaker blocks a command

HookBrake denies a repeated tool call in three situations, each with its own
user-visible tag:

- `[hookbrake:loop-breaker]` - the same command ran repeatedly with no
  workspace change and no observed success (default: blocked on the 3rd
  identical call).
- `[hookbrake:read-thrash]` - the same file was re-read without modification.
- `[hookbrake:ping-pong]` - an A<->B alternation repeated with unchanged
  workspace. This check does not consider outcomes: even an all-success
  alternation is blocked.

## What to do when you hit a block

- Change approach: the block means repeating the same action is not making
  progress, so diagnose differently rather than retrying.
- Editing or adding a file resets the identical-run check because the breaker
  keys on git state - but only do this when the edit is part of the actual
  work, never just to clear a block.
- Start a new session. Loop state is per-session: a new agent session starts
  with empty history. Under `hookbrake wrap`, pass a different `--session`
  value (the default session is shared per project and CI run); native hook
  integrations use the host's own session id.
- If the limits genuinely do not fit your workflow, you can raise them in
  your own global config `~/.hookbrake/config.toml` (for example
  `max_identical_retries = 5`). That is your call to make. Repo-local
  `hookbrake.toml` can only tighten limits unless the global config sets
  `allow_repo_policy_overrides = true`.

## Notes

- Observed-success relief exists only under `hookbrake wrap`, which sees the
  command's exit status itself. Native hook payloads carry no verified exit
  status, so outcomes are recorded as unknown and the normal retry limit
  applies even when a run actually passed.
- The success-streak cap (default 20, after which even identical passing
  reruns are blocked) is not absolute: the block threshold is
  `max(20, max_identical_retries) - 1`, so a global
  `max_identical_retries` above 20 raises it too.
- Read-only status polls on the built-in allowlist (`gh run view`,
  `kubectl get`, `docker ps`, and similar) get the higher identical-call
  limit of 20. The allowlist affects only the identical-run check, not
  ping-pong or read-thrash.

## Measured behavior (v0.3.1, 2026-11-29)

- A flaky test must pass within the first 2 runs; a would-be-passing 3rd
  identical run is blocked, and the denial persists until the git state or
  session changes.
- A fix to the environment that leaves the git tree unchanged (env vars,
  system packages, external services) is invisible to the breaker; the
  legitimate rerun stays blocked under the same session.
