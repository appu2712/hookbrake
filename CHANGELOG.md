# Changelog

## 0.3.0 (candidate, unreleased)

Changes are limited to what is in this branch. Tested offline with the unit suite and a 100-case behaviour matrix; not run inside live Claude Code, Gemini CLI, Cursor or Codex CLI sessions.

### Added
- Advisory stdio MCP server (`check_command`, `redact_text`); see docs/MCP.md. It advises only and does not enforce.
- PreToolUse firewall denies `git commit` and `git tag` commands (including with `-C dir` or `-c k=v` before the subcommand) whose text contains a recognised credential format.
- Test scenarios derived from public Reddit and GitHub reports, labelled reported versus reproduced, with known gaps kept as expected failures.
- tests/behavior_matrix.py: 103 behaviour checks.

### Fixed
- Python 3.10: the TOML fallback parser handles quoted keys, multi-line arrays, `#` inside strings and escapes, and gives clear errors for unsupported syntax.
- A repo-level config can only tighten guardrails, never relax them. Firewall no longer depends on the state store.
- An unreadable global config is now an explicit deny (hook) or error (CLI) instead of silently losing policy.
- Gemini hook timeout is written in milliseconds (5000); Claude stays in seconds. Gemini AfterTool output replacement and Cursor snake_case message fields follow the documented contracts (not run against live tools).
- Uninstall removes only hookbrake hook entries and keeps foreign hooks.
- State and artifact directories are created 0700 and files 0600 (new ones only).
- Secrets are redacted before `compact --save-artifacts`; DB-URL redaction is idempotent; force-push detection works through quotes.
- `rm -rf /*` and close variants (`-- /*`, `/*/`, `/.*`, `~/.*`, `${HOME}/*`) are now denied. Other system paths such as `/usr/*` are not covered.
- Loop breaker treats cosmetic differences (extra spaces, quote style) as the same command when the command has no `$`, backticks, globs or `~`; those are compared as written because quoting changes their meaning.

### Upgrade notes
- Existing Gemini installs with a timeout of 5 should be reinstalled so it becomes 5000.
- Known gaps, not fixed: environment dumps (printenv/env), `git reset --hard`, `terraform destroy`, read-only polling counted as a loop, unprefixed provider keys, generic `NAME=value` secrets.
