# Changelog

## Unreleased

### Fixed
- Strict mode now redacts quoted key/value secrets (`{"api_key": "..."}`, dict reprs) and quoted values containing spaces, punctuation, escaped quotes or real line breaks (redacted whole when the closing quote is within 20,000 characters; before, only the first 8 or so characters of such a value could be redacted and the rest stayed visible), and unquoted values with trailing punctuation (redacted to the next delimiter). A quoted value whose closing quote is missing or farther than 20,000 characters is redacted to the end of the output (fail closed, may remove legitimate text). One level of escaped JSON inside a JSON string is covered. Settings such as `token_count` stay readable. Not covered: two or more levels of escaping, arrays, values under keys without a secret-like word, short values. Default mode is unchanged. Not complete secret detection.
- Firewall: deleting the remote `main` or `master` branch is denied (`git push origin :main`, `:refs/heads/master`, `--delete`, `-d`), under the existing force-push-primary rule. Other branches and tags are not affected. Git options placed before `push` (`git -C repo push --force origin main`) are no longer missed by the force-push rule. Accident prevention for common spellings, not a security boundary: a ref built at run time or a hosting API call is not detected.
- Known limits of the main/master push rules (documented, not changed): `--force-with-lease` and force refspecs such as `+HEAD:main` are allowed; text that merely mentions a denied push, and dry-run pushes, are denied. Redaction, strict mode: a raw apostrophe inside a single-quoted value that is not escaped (`'abc'def'`) ends the value there, so text after it is not redacted; escaped JSON inside a JSON string is covered to one level, including inner escaped quotes and backslashes.
- Failed-assertion context is no longer cut out of pytest failures. Each failing test keeps its failing source statement whole (a multi-line expected list is not split), the head and tail of its E lines, and the first and last 15 E lines of a nested pytest report (the actual result) with its `>` line. Up to 8 failures are detailed; with more, up to 4 representative ones (one per distinct first error line first, then distinct whole E blocks, then distinct statements). Total output (body, detail, footer and hint) is capped at the smaller of the raw log and twice `compact_threshold_chars`, verified from a threshold of 1,000 up; below that the 200-character body floor plus footer and hint apply. Limits: with 5 or more competing failures part of the nested actual output can still be cut (the output says so), and per-call output is larger than before. Found when a baseline run lost the expected lines of a multi-line assertion. Whether this changes agent results is not shown: see docs/real-task-demo.md for the null results.
- When many pytest-style failures do not fit the size budget, the compacted output now also lists the distinct first error lines (the exact full first E line of each failure section, whitespace collapsed, nothing else normalised, so opposite assertions and different quoted values stay separate; these are not proven root causes, and a message with an embedded id or path makes many groups), how many failing tests share each, and example test names, largest group first, using at most 45% of the body budget that remains after reserving the first 3 and last 8 lines, the two fixed notes and a fixed 90-character allowance (the detail block and the size cap in the entry above are separate); the failure id list gets the rest. It says how many first error lines are shown and how many failure sections they cover. The reported length is the whole output (body, detail, footer and hint); see the size cap in the entry above.
- When compaction cannot list every failure, the output now ends with a line giving the raw log path (quoted for the shell) and a `grep` command that lists the FAILED, ERROR and E lines (matching lines only, no surrounding context), and names the `compact_threshold_chars` setting. The size budget and what is kept are unchanged.
- Command checks are now linear-time on long input. Nine shell rules used a trigger word followed by a scan to the end of the line, which was quadratic (a 50,000-character command could take more than 12 seconds against a 5 second hook timeout). They are rewritten as bounded scans, checked against the original patterns by tests/test_linear_rules_equivalence.py and by timing tests at 20k and 200k characters. Decisions for the existing test corpus are unchanged. A package-internal `node_modules/**/.npmrc` path inside a single token longer than 512 characters is no longer exempted, so it is checked as a credential file. The 5000-character command limit is unchanged in this change.
- Identical-retry stop no longer disarmed by self-dirtying commands. Files that tools rewrite on every run (`__pycache__`, `*.pyc`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.coverage`, `*.egg-info` and similar) are left out of the worktree fingerprint, tracked or not. Any other edit or new file still resets the count. Found in a toy Codex run; offline repro only, not a general claim.
- The retry check now compares the fingerprint taken after each call with the one before the next (new `post_git_hash` column, migrated automatically), so a command's own logs and reports do not hide a loop. Changed files up to 1 MB are content-hashed, not only mtime and size. Outside a git repo a bounded file fingerprint is used (5000 files, 20 MB, about 1 second); when a cap is exceeded or git fails or times out the state is unknown and never counted as unchanged. Known limits: git-ignored changes are not seen, and a same-size edit that keeps the file's mtime may not be reported by git itself, so it can go unseen.
- The identical-retry limit is now outcome-aware. `hookbrake wrap` records a verified outcome (exit 0 is success, nonzero is failure); every other source, including native hook payloads, records "unknown" (an `is_error` flag of false is not treated as success). Two failed or unknown identical runs in an unchanged tree still block the third call. A verified success ends that run, so re-running a passing test or polling a service is no longer blocked at the 3rd call. Any identical streak is capped at 20 calls, or at `max_identical_retries` if that is higher. Outcomes are matched to the exact recorded call, so overlapping or concurrent identical commands do not receive each other's result. Native hook sessions keep the 3-call limit. New `outcome` column, migrated automatically.
- `max_identical_retries` above about 20 now takes effect. The recent-call window read for the check was fixed at 22 rows, so a higher setting could never block anything. The window now covers the configured limit.

### Added
- Documentation of a real-project run (python-attrs test suite): docs/real-task-demo.md and a README section.
- Read-only status commands treated as polls (`gh run/pr/issue view|list|checks|status`, `kubectl get|describe`, `docker ps|images|compose ps`) using a positive flag allowlist taken from the vendors' current references; `kubectl -o` only with wide, name, json or yaml. Same 20-call budget as read-only git.
- Global-config-only `readonly_poll_commands` (literal token prefixes). Ignored in repo config.

## 0.3.0 - 2026-11-28

Changes are limited to what is in this branch. Tested offline with the unit suite and a 100-case behaviour matrix; not run inside live Claude Code, Gemini CLI, Cursor or Codex CLI sessions.

### Added
- Advisory stdio MCP server (`check_command`, `redact_text`); see docs/MCP.md. It advises only and does not enforce.
- PreToolUse firewall denies `git commit` and `git tag` commands (including with `-C dir` or `-c k=v` before the subcommand) whose text contains a recognised credential format.
- Test scenarios derived from public Reddit and GitHub reports, labelled reported versus reproduced, with known gaps kept as expected failures.
- tests/behavior_matrix.py: 163 behaviour checks, run once per profile (default and `--strict`).

### Fixed
- Git global-option matching for the commit/tag secret check no longer backtracks exponentially (a ~100 character command of repeated `-C` options could stall the hook). Commands over 5000 characters are now denied with an explicit `command-too-long` reason instead of being scanned, because several line-scanning rules are quadratic; split the command or write large files with the editor tool.
- The `rm -rf` root/home/wildcard rule now also matches when the target is followed directly by a shell delimiter (`;`, `|`, `&`, `)`, `>`, `<`, backtick), for example `rm -rf /;ls`. Regex rule only: it is not a parser and does not cover every way to build a command.
- Python 3.10: the TOML fallback parser handles quoted keys, multi-line arrays, `#` inside strings and escapes, and gives clear errors for unsupported syntax.
- A repo-level config can only tighten guardrails, never relax them. Firewall no longer depends on the state store.
- An unreadable global config is now an explicit deny (hook) or error (CLI) instead of silently losing policy.
- Gemini hook timeout is written in milliseconds (5000); Claude stays in seconds. Gemini AfterTool output replacement and Cursor snake_case message fields follow the documented contracts (not run against live tools).
- Uninstall removes only hookbrake hook entries and keeps foreign hooks.
- State and artifact directories are created 0700 and files 0600 (new ones only).
- Secrets are redacted before `compact --save-artifacts`; DB-URL redaction is idempotent; force-push detection works through quotes.
- `rm -rf /*` and close variants (`-- /*`, `/*/`, `/.*`, `~/.*`, `${HOME}/*`) are now denied. Other system paths such as `/usr/*` are not covered.
- Loop breaker treats cosmetic differences (extra spaces, quote style) as the same command when the command has no `$`, backticks, globs or `~`; those are compared as written because quoting changes their meaning.

### Added (opt-in and default behaviour added after the first candidate)
- `strict_policy` (off by default; a repo config can only turn it on). When on it denies `git reset --hard`, `git clean -f/-d`, `git checkout -- .`, `git restore .`, `terraform|tofu|pulumi destroy`, `kubectl delete namespace`, SQL `DROP DATABASE|SCHEMA|TABLE` and bare `printenv`/`env`/`export -p`, and redacts generic `NAME=value` secrets (including quoted values with spaces), `mysql -pPASSWORD`, `sshpass -p` and `--password VALUE`.
- `hookbrake doctor`: read-only setup report; says "unknown" for sandbox or container state. docs/CONTAINMENT.md explains what a hook cannot cover. docs/LIVE_TEST.md is a checklist for running the adapters in a real tool; it has not been run.
- Default: `rm -rf` on top-level system directories (/usr, /bin, /etc, /var, /home, /opt and similar) is denied. Scoped paths such as /var/tmp/x stay allowed.
- Default: reads of `.npmrc` and `.kube/config` are denied like `.env`. `.npmrc.example` and similar names stay allowed.
- Default: repeated read-only git inspection (`git status`, `log`, `diff`, `show`, `rev-parse`, `ls-files`, `describe`, `remote -v`, `branch` listing, with optional `-C dir`) is allowed up to 19 repeats before the retry breaker trips. Any other command, or one with redirects, chaining or substitution, keeps the limit of 3.

### Output compaction (audited on realistic logs)
- The compactor kept failure evidence only for a few formats. An audit with 25 log shapes found it dropped the error from rustc (`error[E0308]`), npm (`ERR!`), Java stack traces, tsc, segmentation faults, `fatal:` lines and deprecation warnings, and dropped the final summary line and later failures when a run had over 100 failures. The failure marker set is wider, failure blocks are kept alternately from the start and the end, the first 3 and last 8 lines are reserved, and passing-test lines that carry a warning, error note or timing note are kept. Tests: tests/test_compactor_realistic.py.
- Compaction is lossy by design. Output with no recognisable failure or warning marker keeps only the start and end plus the raw-log pointer, so a detail in the middle of a long plain output is not shown to the agent. The hooks and `hookbrake wrap` save the full raw log to `~/.hookbrake/artifacts/`; `hookbrake compact` only does so with `--save-artifacts`.
- Character reduction on the benchmark logs is not a measure of agent accuracy or total token saving, and has not been measured on real agent sessions.
- Default: `node -e 'console.log(process.env.HOME)'` is no longer mistaken for a `.env` read.

### Compatibility note
- Gemini CLI: consumer Google login stopped working on 2026-06-18 per Google; the Gemini adapter is untested live and there is no Antigravity CLI adapter (see README).

### Compaction follow-ups (v17)
- Many failures: when per-failure context does not fit, failing test ids are listed back to back (shortened to the bare id if needed). 30, 40 and 100 distinct failing tests keep every id; 300 and 1000 list as many as fit from both ends and say how many remain only in the raw log.
- Measured limits at the 4,000-char default: every id kept up to about 90 short pytest ids or about 30 long ones; beyond that ids are shortened, then truncated with a count. Not all failures are always preserved.
- Huge lines keep windows around the first, middle and last failure marker (or start, middle and end when there is no marker).
- Large-input time: a substring prefilter brings 400k lines (13.9 MB) from 5.4 s back to about 1.1 s. A randomized test checks the prefilter never hides a regex match.
- Strict redaction no longer redacts names ending in NAME, PREFIX, SUFFIX, LABEL or REF (`client_secret_name`).
- The MongoDB URI test fixture is built from parts on a reserved `.invalid` host, because GitHub secret scanning flagged the earlier literal (synthetic, see the PR).

### Review follow-ups (v16)
- Default: copying or archiving credential files (`cp .npmrc /tmp/x`, `mv .env ...`, `rsync ~/.ssh/id_rsa ...`) is denied like reading them; a package's own `node_modules/**/.npmrc` is allowed; `chmod|chown -R` on `/`, `~` or a top-level system directory is denied.
- Strict: `aws s3 rm --recursive`, `aws s3 rb --force`, `docker system|volume prune` and `docker image prune -a` are denied. Redaction also covers `redis-cli -a`, `curl -u user:pass`, `docker login -p`, `aws configure set aws_secret_access_key`, `openssl -k` and `-pass pass:`; unquoted values need 8 or more characters; names that only contain a keyword inside a word (`tokenizer`) are not redacted. Not covered: unquoted passwords with spaces and `PASSWORD: some words` lines.
- Lockfile collapse matches the exact file name, so `docs/yarn.lock.md` is no longer collapsed. Lockfile sections over 12 lines are still replaced by a one-line summary.
- The 20th identical read-only git command in a row is blocked (19 are allowed), tested at the boundary.
- Not changed by design (documented): `git stash drop`, `git branch -D`, shell loops or other languages that build the environment dump.

### Behaviour to know
- Commands longer than 5000 characters are denied (`command-too-long`) while destructive-command or exfiltration blocking is on. This also blocks legitimate large heredocs; split them or use the editor tool. The cap is not configurable.
- The firewall and redactor are regex rules, not a shell parser or a sandbox.
- Strict mode is pattern-based. Handled: `git clean -n/--dry-run`, `git restore --staged`, `env | grep NAME` and `grep 'DROP TABLE' file` are allowed; names such as `TOKEN_COUNT=` or `API_KEY_FILE=` are not redacted; quoted passwords with spaces (`PASSWORD="a b c"`, `mysql -p'a b'`, `--password 'a b'`) are redacted. Environment dumps are also caught when written as `/usr/bin/env`, `command env`, `declare -x`, `compgen -e`, bare `set`, `cat /proc/self/environ`, and `python|node|ruby|perl` one-liners that print the whole environment (`os.environ`, `process.env`, `ENV.to_h`, `%ENV`); single-variable reads stay allowed. Still wrong in some cases: SQL `DROP` mentioned inside `echo`/`cat` is denied, other search tools are not recognised, unquoted passwords with spaces are not redacted, and environment dumps built other ways (shell loops, other languages) are not caught.
- Not validated in live Claude Code, Gemini CLI, Cursor or Codex CLI sessions.

### Upgrade notes
- Existing Gemini installs with a timeout of 5 should be reinstalled so it becomes 5000.
- Known gaps in the default profile by design: environment dumps, `git reset --hard`, `terraform destroy` and generic `NAME=value` secrets are allowed unless `strict_policy = true`.
